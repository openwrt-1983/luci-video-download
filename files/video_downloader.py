#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
OpenWrt Video Downloader v3.0
=============================
🔧 多源管理系统 (最多99个源)
🔍 多源并发搜索
🎯 自动探测 m3u8/HLS 下载链接
🎞️ FFmpeg 全自动: 下载+解密key+合并ts+封装MP4
🐍 直链下载: Python urllib 标准库 (v3.2 起已移除 aria2)
"""

import os
import sys
import json
import time
import random
import re
import glob
import hashlib
import shutil
import subprocess
import threading
import socket
import socketserver
import urllib.request
import urllib.parse
import urllib.error
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs, urljoin

# ============= 路径 =============
# 归置原则 (按 OpenWrt 标准路径, 不乱搬):
#   /etc/config/videodownload           主配置, 标准 UCI 路径, 不动
#   /etc/init.d/videodownload           启动脚本, 标准路径, 不动
#   /usr/bin/video_downloader.py        可执行脚本, 标准路径, 不动
#   /usr/lib/lua/luci/...               LuCI controller/view, 标准路径, 不动
#   /usr/videodownload                  没有标准出处的运行数据: 任务/日志/封面缓存/源列表
#   /mnt/sdc1/downloads/.vdcache        下载分片缓存, 跟随下载目录, 和成品在同一块盘; 不进 /usr/videodownload
# 每集临时目录下载完即删, 用户只看到干净的剧名/集名成品。
STATE_DIR = "/usr/videodownload"
TASK_FILE = os.path.join(STATE_DIR, "tasks.json")
LOG_DIR = os.path.join(STATE_DIR, "logs")
PIC_CACHE_DIR = os.path.join(STATE_DIR, "pic_cache")
SOURCES_FILE = os.path.join(STATE_DIR, "videodownload_sources.json")   # 源列表: 归置到 /usr/videodownload
LEGACY_SOURCES_FILE = "/etc/config/videodownload_sources.json"        # 旧路径: 启动时自动迁入新路径
DEFAULT_DOWNLOAD_PATH = "/mnt/sdc1/downloads"
DL_CACHE_SUBDIR = ".vdcache"                                 # 下载缓存目录名, 位于下载盘根下
DL_CACHE_DIR = os.path.join(DEFAULT_DOWNLOAD_PATH, DL_CACHE_SUBDIR)  # 默认值; 实际以 get_dl_cache_dir() 为准

def get_dl_cache_dir():
    """下载分片缓存目录: 跟随 download_path 设置, 放下载盘/.vdcache。"""
    base = str(config.get('download_path', DEFAULT_DOWNLOAD_PATH) or DEFAULT_DOWNLOAD_PATH).strip().strip("'\"")
    return os.path.join(base or DEFAULT_DOWNLOAD_PATH, DL_CACHE_SUBDIR)
MAX_UPLOAD_FILES = 99      # 一次最多上传 99 个配置文件 (阿龙明确要求: 99 是文件个数)
MAX_SOURCES = 9999         # 源总数上限放宽 (不再卡 99, 否则多文件导入无意义)

# ============= 全局 =============
config = {}
TASK_PROCS = {}          # task_id ->subprocess.Popen, 用于真正取消 ffmpeg 进程
TASK_PROCS_LOCK = threading.Lock()
LAST_SEARCH_DIAG = {}    # 最近一次搜索的诊断明细 (每源请求URL/条数/错误), 供前端展示

# 下载并发闸门: 控制"同时最多几个任务在下载"
# 三种模式(由 config.download_mode 决定, 保存设置后即时生效):
#   serial  = 一集一集下, 一次只下 1 集
#   limited = 每次最多 N 集一起下 (N = config.max_concurrent_downloads, 用户可填)
#   all     = 全部一起下, 不限制
DL_SLOT_COND = threading.Condition()
DL_RUNNING = 0           # 当前占用槽位(真正在下载)的任务数

def _download_limit():
    """返回当前允许的同时下载数; 0 表示不限制"""
    mode = str(config.get('download_mode', 'limited') or 'limited').strip()
    if mode == 'serial':
        return 1
    if mode == 'all':
        return 0
    try:
        n = int(config.get('max_concurrent_downloads', '3'))
    except (ValueError, TypeError):
        n = 3
    return max(1, min(n, 99))

def _acquire_dl_slot(task_id):
    """申请下载槽位; 排队时标记 queued, 被取消则返回 False。占用后须 _release_dl_slot()"""
    global DL_RUNNING
    with DL_SLOT_COND:
        while True:
            if is_cancelled(task_id):
                return False
            limit = _download_limit()
            if limit == 0 or DL_RUNNING < limit:
                DL_RUNNING += 1
                return True
            update_task(task_id, status='queued',
                        last_update=time.strftime('%H:%M:%S'))
            # 等别的任务释放槽位, 或配置变更唤醒; 定时醒来复查取消/新配置
            DL_SLOT_COND.wait(timeout=2)

def _release_dl_slot():
    global DL_RUNNING
    with DL_SLOT_COND:
        DL_RUNNING = max(0, DL_RUNNING - 1)
        DL_SLOT_COND.notify_all()

def _notify_dl_config_changed():
    """配置变更(模式/并发数)后唤醒排队任务, 让新值立即生效"""
    with DL_SLOT_COND:
        DL_SLOT_COND.notify_all()

def _gen_id():
    """生成 8 位随机 ID。用 random+time(都在 python3-base 里, 必装),
    替代 uuid —— uuid 在 OpenWrt python3-light 常拆成独立包 python3-uuid,
    OP21~OP24 各版本包名/拆分不一致, 去掉这个硬依赖才通用。"""
    random.seed(time.time_ns() ^ id(object()))
    return '%08x' % random.getrandbits(32)

def is_cancelled(task_id):
    """任务是否已被用户取消 (python 下载循环里轮询用)"""
    t = get_task_by_id(task_id)
    return (not t) or t.get('status') == 'cancelled'

# ============= 目录 & 存储 =============
def ensure_state_dir():
    os.makedirs(STATE_DIR, exist_ok=True)
    os.makedirs(LOG_DIR, exist_ok=True)
    os.makedirs(PIC_CACHE_DIR, exist_ok=True)
    os.makedirs(get_dl_cache_dir(), exist_ok=True)   # 下载分片缓存: 跟随下载目录
    _migrate_legacy_sources()

def _migrate_legacy_sources():
    """把旧路径 /etc/config/videodownload_sources.json 的源列表迁到 /usr/videodownload。
    仅当新路径不存在、旧路径存在时迁一次; 复制成功后再删旧文件(真·归置, /etc 下不再留)。
    重装恢复靠 sysupgrade.conf 里的 /usr/videodownload 条目, 不依赖旧路径。"""
    try:
        if not os.path.exists(SOURCES_FILE) and os.path.exists(LEGACY_SOURCES_FILE):
            import shutil as _sh
            _sh.copy2(LEGACY_SOURCES_FILE, SOURCES_FILE)
            if os.path.getsize(SOURCES_FILE) == os.path.getsize(LEGACY_SOURCES_FILE):
                os.remove(LEGACY_SOURCES_FILE)
                print(f"[源列表迁移] {LEGACY_SOURCES_FILE} -> {SOURCES_FILE} (旧文件已删)")
            else:
                print(f"[源列表迁移⚠️] 大小不一致, 保留旧文件: {LEGACY_SOURCES_FILE}")
    except Exception as e:
        print(f"[源列表迁移⚠️] 失败: {e}")

# tasks.json 读写全局锁 —— 关键修复:
# 67 个下载线程 + 每集进度监视线程并发 update_task, 旧的 load→改→save 无锁,
# 后写的线程会用自己那份旧快照整个覆盖 tasks.json, 把别的任务冲掉/状态回退,
# 表现为"任务建了却不动/进度乱跳/任务消失"。本地并发模拟已复现。
TASKS_LOCK = threading.RLock()


def load_tasks():
    ensure_state_dir()
    with TASKS_LOCK:
        if os.path.exists(TASK_FILE):
            try:
                with open(TASK_FILE, 'r') as f:
                    data = json.load(f)
                return data if isinstance(data, list) else []
            except Exception as e:
                # 损坏/半截文件: 留一份 .bad 证据, 返回空, 不让服务崩
                print(f"[任务读取失败] {e}")
                try:
                    shutil.copyfile(TASK_FILE, TASK_FILE + '.bad')
                except Exception:
                    pass
    return []


def save_tasks(tasks):
    ensure_state_dir()
    with TASKS_LOCK:
        tmp = TASK_FILE + '.tmp'
        try:
            with open(tmp, 'w') as f:
                json.dump(tasks, f, ensure_ascii=False, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, TASK_FILE)   # 原子替换, 读端永远看到完整文件
        except Exception as e:
            print(f"[任务保存失败] {e}")
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
            except Exception:
                pass


def update_task(task_id, **kwargs):
    """原子读-改-写单个任务: 全程在锁内, 多线程更新互不覆盖。"""
    with TASKS_LOCK:
        tasks = load_tasks()   # RLock 可重入, 不会死锁
        target = None
        for t in tasks:
            if t['id'] == task_id:
                t.update(kwargs)
                target = t
                break
        if target is not None:
            save_tasks(tasks)
        return target

# ============= 源管理 (核心) =============
"""
源格式 (统一的 VOD JSON API):
{
    "id": "自动生成",
    "name": "源名称",
    "enabled": true/false,
    "search_url": "https://api.xxx.com/api/vod/?ac=list&wd={keyword}",
    "detail_url": "https://api.xxx.com/api/vod/?ac=detail&ids={id}",
    "timeout": 8
}
{keyword} → 搜索词, {id} → vod_id

搜索响应格式 (通用):
{"list": [{"vod_id": "123", "vod_name": "xxx", "type_name": "电影", ...}]}

详情响应格式 (通用):
{"list": [{"vod_id": "123", "vod_name": "xxx", 
    "vod_play_from": "$$$分隔的播放源名",
    "vod_play_url": "###分隔的播放列表, 每集用 # 分隔, 名$URL"
}]}
"""

# 内置默认源 (2026-12-11 真机实测: 旧 sojson/aikan/ysou 域名已全部失效 NXDOMAIN,
# 换成一批经插件代码实测能搜出结果的活源)
DEFAULT_SOURCES = [
    {"id": "src_ffzy",   "name": "非凡资源", "enabled": True, "timeout": 12,
     "search_url": "https://api.ffzyapi.com/api.php/provide/vod/?ac=videolist&wd={keyword}",
     "detail_url": "https://api.ffzyapi.com/api.php/provide/vod/?ac=detail&ids={id}"},
    {"id": "src_360zy",  "name": "360资源",  "enabled": True, "timeout": 12,
     "search_url": "https://360zyzz.com/api.php/provide/vod/?ac=videolist&wd={keyword}",
     "detail_url": "https://360zyzz.com/api.php/provide/vod/?ac=detail&ids={id}"},
    {"id": "src_jinying","name": "金鹰点播", "enabled": True, "timeout": 12,
     "search_url": "https://jinyingzy.com/api.php/provide/vod/?ac=videolist&wd={keyword}",
     "detail_url": "https://jinyingzy.com/api.php/provide/vod/?ac=detail&ids={id}"},
    {"id": "src_uku",    "name": "U酷影视",  "enabled": True, "timeout": 12,
     "search_url": "https://api.ukuapi88.com/api.php/provide/vod/?ac=videolist&wd={keyword}",
     "detail_url": "https://api.ukuapi88.com/api.php/provide/vod/?ac=detail&ids={id}"},
    {"id": "src_guangsu","name": "光速资源", "enabled": True, "timeout": 12,
     "search_url": "https://api.guangsuapi.com/api.php/provide/vod/?ac=videolist&wd={keyword}",
     "detail_url": "https://api.guangsuapi.com/api.php/provide/vod/?ac=detail&ids={id}"},
    {"id": "src_huya",   "name": "虎牙资源", "enabled": True, "timeout": 12,
     "search_url": "https://www.huyaapi.com/api.php/provide/vod/?ac=videolist&wd={keyword}",
     "detail_url": "https://www.huyaapi.com/api.php/provide/vod/?ac=detail&ids={id}"},
    {"id": "src_wujin",  "name": "无尽影视", "enabled": True, "timeout": 12,
     "search_url": "https://api.wujinapi.com/api.php/provide/vod/?ac=videolist&wd={keyword}",
     "detail_url": "https://api.wujinapi.com/api.php/provide/vod/?ac=detail&ids={id}"},
]

def _ensure_search_keyword(su):
    """确保 search_url 含 {keyword} 占位符, 否则搜索时关键词进不了 URL。
    旧版导入逻辑在 api 已带 ac=list 时不补占位符, 导致存量源搜索失效(手机能搜网页不能)。
    这里兜底补 wd={keyword}。"""
    if not su:
        return su
    if '{keyword}' in su:
        return su
    sep = '&' if '?' in su else '?'
    return f"{su}{sep}wd={{keyword}}"

def load_sources():
    """加载源列表"""
    if not os.path.exists(SOURCES_FILE):
        save_sources(DEFAULT_SOURCES)
        return DEFAULT_SOURCES
    try:
        with open(SOURCES_FILE, 'r') as f:
            sources = json.load(f)
            if not sources:
                return DEFAULT_SOURCES
            # 自愈: 给旧版导入的缺占位符源补 {keyword}, 无需删源/重新导入
            # 成人源的 enabled 状态由搜索页🔞勾选框统一管理(见 /api/adult-enabled):
            #   勾选=启用(绿,参与搜索) / 不勾=禁用(红,不参与)。
            # 这里不再在启动时强制禁用成人源, 否则勾选框即使勾上, 源也是红的进不了搜索池。
            fixed = False
            for s in sources:
                if not isinstance(s, dict):
                    continue
                if 'search_url' in s:
                    new_su = _ensure_search_keyword(s['search_url'])
                    if new_su != s['search_url']:
                        s['search_url'] = new_su
                        fixed = True
            if fixed:
                save_sources(sources)   # 回写, 一次修复永久生效
            return sources
    except Exception:
        return DEFAULT_SOURCES

def save_sources(sources):
    try:
        # 确保目录
        os.makedirs(os.path.dirname(SOURCES_FILE), exist_ok=True)
        with open(SOURCES_FILE, 'w') as f:
            json.dump(sources, f, ensure_ascii=False, indent=2)
        return True
    except Exception as e:
        print(f"Save sources error: {e}")
        return False

def is_adult_source(s):
    """统一判断一个源是否为成人源: is_adult 标记 或 名字带🔞"""
    if not isinstance(s, dict):
        return False
    return s.get('is_adult') is True or '🔞' in str(s.get('name', ''))

def get_adult_state():
    """成人源当前启用状态: enabled_count/total。总数为0时 enabled=False。"""
    adults = [s for s in load_sources() if is_adult_source(s)]
    on = sum(1 for s in adults if s.get('enabled', True))
    return {"enabled": bool(adults) and on == len(adults),
            "enabled_count": on, "total": len(adults)}

def set_adult_enabled(enabled):
    """启用/禁用所有成人源并回写。勾选框=总开关, 三者(勾选/颜色/搜索)一致。"""
    sources = load_sources()
    changed = 0
    for s in sources:
        if is_adult_source(s) and bool(s.get('enabled', True)) != bool(enabled):
            s['enabled'] = bool(enabled)
            changed += 1
    if changed:
        save_sources(sources)
    state = get_adult_state()
    state["success"] = True
    state["changed"] = changed
    return state

def get_enabled_sources():
    return [s for s in load_sources() if s.get('enabled', True)]

def extract_subscription_links(html):
    """从导航网页里提取订阅链接(盒子迷那种 copyLinkToClipboard 页面)。
    只认 http(s) 链接, 去重, 最多 30 个, 避免无限递归/刷屏。
    """
    if not html or '<' not in html:
        return []
    links = []
    # 盒子迷页面: copyLinkToClipboard('https://...')
    for m in re.findall(r"copyLinkToClipboard\(\s*['\"](https?://[^'\"]+)['\"]\s*\)", html):
        links.append(m)
    # 通用: <a href="http..."> 里的链接
    for m in re.findall(r'href\s*=\s*["\'](https?://[^"\']+)["\']', html):
        links.append(m)
    # 去重保序
    seen, out = set(), []
    for u in links:
        u = u.strip()
        if u and u not in seen:
            seen.add(u)
            out.append(u)
    return out[:30]

def import_from_nav_page(links, name=None):
    """逐个访问导航页提取的链接, 解析出能用的 type=1 源并批量导入。
    返回汇总: 试了几个、新增几个、跳过原因。
    """
    candidates = []   # 可导入的源 dict
    detail = []       # 每个链接的处理结果
    for url in links:
        d = http_get(url, timeout=12)
        if not d:
            detail.append("❌ 连不上: " + url[:50])
            continue
        c = re.sub(r'(?m)^\s*//[^\n]*$', '', d)
        c = re.sub(r'/\*.*?\*/', '', c, flags=re.DOTALL)
        try:
            j = json.loads(c)
        except Exception:
            detail.append("⏭️ 非订阅(网页): " + url[:50])
            continue
        sites = []
        if isinstance(j, dict):
            if isinstance(j.get('sites'), list):
                sites = j['sites']
            elif isinstance(j.get('data'), dict) and isinstance(j['data'].get('sites'), list):
                sites = j['data']['sites']
        if not sites:
            detail.append("⏭️ 无sites: " + url[:50])
            continue
        usable = 0
        for s in sites:
            if not isinstance(s, dict):
                continue
            nm = str(s.get('name', '')).strip()
            api = str(s.get('api', '')).strip()
            if not nm or not api:
                continue
            if str(s.get('type', 0)) == '3':
                continue   # 爬虫源用不上; 成人源照常导入并打标记, 搜索时才过滤
            usable += 1
            candidates.append({'name': nm, 'api': api, 'type': s.get('type', 1),
                               'is_adult': (s.get('is_adult') is True or '🔞' in nm)})
        detail.append("✅ %s: %d个源(可用%d)" % (url[:45], len(sites), usable))
    if not candidates:
        return {"success": False, "imported": 0,
                "error": "导航页里找到 %d 个链接，但没有一个提供本项目可用的标准源（都是爬虫源/连不上/网页）。" % len(links),
                "detail": detail}
    # 复用统一导入逻辑(含去重/源上限/成人标记)
    payload = json.dumps({'sites': candidates}, ensure_ascii=False)
    r = import_config_content(payload, name_prefix=name)
    r['detail'] = detail
    r['message'] = "导航页 %d 个链接 → 可用源 %d 个；%s" % (
        len(links), len(candidates), r.get('message', ''))
    return r

def smart_add_source(raw, name=None):
    """
    智能添加: 用户只贴一个地址, 自动判断类型并推断接口。
    返回 (result_dict)。支持:
      1) TVBox 订阅 JSON → 复用 import_subscription 批量导入
      2) 单条 VOD API (返回 {"list":[...]}) → 推断 search/detail 后添加
      3) 其它 → 明确报错, 不瞎加
    """
    raw = (raw or '').strip()
    if not raw:
        return {"success": False, "error": "地址不能为空"}
    if not raw.startswith(('http://', 'https://')):
        return {"success": False, "error": "地址必须以 http:// 或 https:// 开头"}

    data = http_get(raw, timeout=15)
    if not data:
        return {"success": False, "error": "无法访问该地址（超时或无法连接）"}

    # 清理订阅 JSON 里常见的注释 (只匹配行首 //, 不能误伤 URL 里的 https://)
    clean = re.sub(r'(?m)^\s*//[^\n]*$', '', data)
    clean = re.sub(r'/\*.*?\*/', '', clean, flags=re.DOTALL)
    try:
        j = json.loads(clean)
    except Exception:
        # 不是 JSON: 可能是"盒子迷"这类导航网页, 自动提取里面的真订阅地址再解析
        nav = extract_subscription_links(data)
        if nav:
            return import_from_nav_page(nav, name=name)
        return {"success": False,
                "error": "该地址返回的不是 JSON 接口（可能是网页），且没找到可解析的订阅链接。需要返回 {\"list\":[...]} 的API地址，或TVBox订阅JSON地址"}

    # 订阅配置: 有 sites 数组
    if isinstance(j, dict) and ('sites' in j or ('data' in j and isinstance(j['data'], dict) and 'sites' in j['data'])):
        r = import_subscription(raw)
        r['message'] = ("订阅导入: 新增 %d 个, 跳过 %d 个(爬虫/不可搜索源不支持)" %
                        (r.get('imported', 0), len(r.get('skipped', [])))) if r.get('success') else r.get('error', '导入失败')
        return r

    # 单条 VOD API: 返回 list/vod
    if isinstance(j, dict) and ('list' in j or 'vod' in j):
        su = raw
        if '{keyword}' not in su:
            # 尝试常见搜索参数: wd / keyword
            if 'wd=' not in su and 'keyword=' not in su:
                sep = '&' if '?' in su else '?'
                su = su + sep + 'wd={keyword}'
        du = su.replace('ac=list', 'ac=detail').replace('wd={keyword}', 'ids={id}').replace('keyword={keyword}', 'ids={id}')
        nm = (name or '').strip() or urlparse(raw).netloc or '新源'
        src, err = add_source(nm, su, du)
        if err:
            return {"success": False, "error": err}
        return {"success": True, "imported": 1, "message": "已添加: " + nm, "sources": [src]}

    return {"success": False, "error": "无法识别的 JSON 结构（既不是订阅也不是VOD接口）"}

def add_source(name, search_url, detail_url=None):
    """添加新源"""
    sources = load_sources()
    if len(sources) >= MAX_SOURCES:
        return None, f"最多支持{MAX_SOURCES}个源"
    
    src_id = f"src_{_gen_id()}"
    new_src = {
        "id": src_id,
        "name": name,
        "enabled": True,
        "search_url": search_url,
        "detail_url": detail_url or search_url.replace("ac=list", "ac=detail"),
        "timeout": 10,
    }
    sources.append(new_src)
    save_sources(sources)
    return new_src, None

def update_source(src_id, **kwargs):
    sources = load_sources()
    for s in sources:
        if s['id'] == src_id:
            s.update(kwargs)
            save_sources(sources)
            return s
    return None

def delete_source(src_id):
    sources = load_sources()
    sources = [s for s in sources if s['id'] != src_id]
    save_sources(sources)
    return True

def test_source(src):
    """测试源是否可用 —— 用带回退和错误诊断的 http_get_ex, 失败时显示真实原因"""
    url = src['search_url'].replace('{keyword}', urllib.parse.quote('测试'))
    data, err = http_get_ex(url, timeout=src.get('timeout', 10))
    if err:
        return False, "请求失败: " + err[:120]
    if not data:
        return False, "空响应"
    try:
        j = json.loads(data)
        if 'list' in j or 'vod' in j:
            return True, "可用 (%d 条)" % len(j.get('list') or j.get('vod') or [])
        return False, "格式异常: 无 list/vod 字段, code=%s msg=%s" % (
            str(j.get('code', ''))[:30], str(j.get('msg', ''))[:30])
    except Exception as e:
        return False, "JSON解析失败: " + str(e)[:80]

# ============= 订阅导入 (TVBox格式) =============
def import_subscription(sub_url):
    """
    从 TVBox 订阅链接导入源
    订阅格式: JSON 包含 sites 数组
    只提取 type=1 (标准VOD JSON API) 的源
    """
    # 下载订阅
    print(f"📥 导入订阅: {sub_url}")
    data = http_get(sub_url, timeout=15)
    if not data:
        return {"success": False, "error": "无法下载订阅链接", "imported": 0}
    
    # 清理注释 (TVBox JSON 里可能有 // 注释; 只匹配行首, 不误伤 https://)
    data_clean = re.sub(r'(?m)^\s*//[^\n]*$', '', data)
    data_clean = re.sub(r'/\*.*?\*/', '', data_clean, flags=re.DOTALL)
    
    try:
        sub = json.loads(data_clean)
    except json.JSONDecodeError as e:
        return {"success": False, "error": f"JSON解析失败: {str(e)[:100]}", "imported": 0}
    
    # 处理多种格式
    sites = []
    
    if isinstance(sub, list):
        # 直接就是 sites 数组
        sites = sub
    elif isinstance(sub, dict):
        # TVBox 完整配置
        sites = sub.get('sites', [])
        if not sites and 'data' in sub:
            sites = sub['data'].get('sites', [])
    
    if not sites:
        return {"success": False, "error": "未找到 sites 数组", "imported": 0, "raw": str(sub)[:200]}
    
    imported = []
    skipped = []
    sources = load_sources()   # 必须循环前初始化: 全被跳过时, 末尾 save_sources 仍需它
    
    for site in sites:
        if not isinstance(site, dict):
            continue
        
        name = site.get('name', '').strip()
        api = site.get('api', '').strip()
        stype = site.get('type', 0)
        searchable = site.get('searchable', 1)
        key = site.get('key', '')
        ext = site.get('ext', '')
        
        if not name or not api:
            skipped.append(f"❌ {name or '无名'}: 缺name/api")
            continue
        
        # 只处理 type=1 (标准 JSON API) 且 searchable=1
        # type=3 是 TVBox 爬虫，我们跑不了
        if stype not in (1, "1", None):
            skipped.append(f"⏭️  {name}: type={stype} (爬虫/非标准API，跳过)")
            continue
        
        if str(searchable) not in ('1', 'true', 'True', ''):
            skipped.append(f"⏭️  {name}: 不可搜索")
            continue

        # 成人源照常导入, 只打标记; 是否在搜索中出现由搜索时的开关决定(不写配置文件)
        adult_flag = site.get('is_adult') is True or '🔞' in name

        # 构建搜索/详情 URL
        # 【关键】search_url 必须含 {keyword} 占位符, 否则关键词进不了 URL,
        # 搜索变成拉列表首页 → 手机能搜而网页搜不到。
        search_url = api
        detail_url = api
        
        # 推断 ac=list 格式
        if '{keyword}' in api or 'wd=' in api or 'keyword' in api.lower():
            # 已经带搜索参数
            search_url = api if '{keyword}' in api else api + '{keyword}'
            detail_url = api.replace('{keyword}', '').replace('wd=', 'ids=').replace('keyword=', 'ids=')
        elif 'ac=' in api:
            # 已有 ac 参数但没有搜索词: 补 wd={keyword}
            search_url = api.replace('ac=detail', 'ac=list') if 'ac=detail' in api else api
            sep = '&' if '?' in search_url else '?'
            search_url = f"{search_url}{sep}wd={{keyword}}"
            detail_url = api.replace('ac=list', 'ac=detail') if 'ac=list' in api else api
            detail_url = detail_url.split('{keyword}')[0] + '{id}' if 'wd=' in detail_url else f"{detail_url}{sep}ids={{id}}"
        else:
            # 通用拼接
            sep = '&' if '?' in api else '?'
            search_url = f"{api}{sep}ac=list&wd={{keyword}}"
            detail_url = f"{api}{sep}ac=detail&ids={{id}}"
        
        # 处理 ext 扩展
        if ext:
            detail_url += f"&ext={ext}" if '?' in detail_url else f"?ext={ext}"
        
        # 避免重复（按 api + name 去重）
        sources = load_sources()
        existing = [s for s in sources if s['search_url'] == search_url or s['name'] == name]
        if existing:
            skipped.append(f"🔁 {name}: 已存在，跳过")
            continue
        
        # 添加源
        if len(sources) >= MAX_SOURCES:
            skipped.append(f"🛑 {name}: 已达{MAX_SOURCES}个上限")
            break
        
        src_id = f"src_{_gen_id()}"
        new_src = {
            "id": src_id,
            "name": name,
            "enabled": True,
            "search_url": search_url,
            "detail_url": detail_url,
            "timeout": 10,
            "from_subscription": sub_url[:60],
        }
        if adult_flag:
            new_src["is_adult"] = True
        sources.append(new_src)
        imported.append(new_src)
    
    save_sources(sources)
    
    return {
        "success": True,
        "imported": len(imported),
        "skipped": skipped,
        "sources": imported,
        "total_found": len(sites),
    }

def add_sources_bulk(sources_list):
    """批量添加源"""
    sources = load_sources()
    added = []
    skipped = []
    
    for s in sources_list:
        if len(sources) + len(added) >= MAX_SOURCES:
            skipped.append(f"已达{MAX_SOURCES}个上限")
            break
        
        name = s.get('name', '').strip()
        su = s.get('search_url', '').strip()
        if not name or not su:
            skipped.append(f"缺name或url")
            continue
        
        # 去重
        if any(x['search_url'] == su or x['name'] == name for x in sources + added):
            skipped.append(f"{name}: 已存在")
            continue
        
        src_id = f"src_{_gen_id()}"
        added.append({
            "id": src_id,
            "name": name,
            "enabled": True,
            "search_url": su,
            "detail_url": s.get('detail_url') or su.replace('ac=list', 'ac=detail'),
            "timeout": 10,
        })
    
    sources.extend(added)
    save_sources(sources)
    return added, skipped

def import_config_content(content, name_prefix=None):
    """解析上传的配置文件内容(任意后缀名, 按文本读)。
    支持: api_site 字典(用户 config.json 那种) / sites 数组 / 单条 API。
    格式不对(非JSON)明确报错; 爬虫源(type=3)、不可搜索、重复一律跳过。
    【成人源】导入时完全导入, 只打 is_adult 标记; 是否参与搜索由搜索请求参数
    include_adult 决定, 不写 UCI 配置, 页面刷新后默认不勾选。
    name_prefix: 可选名称前缀, 自定义导入源的显示名。
    """
    if not content or not content.strip():
        return {"success": False, "error": "文件内容为空"}
    # 清理注释(只匹配行首 //, 不误伤 https://)
    clean = re.sub(r'(?m)^\s*//[^\n]*$', '', content)
    clean = re.sub(r'/\*.*?\*/', '', clean, flags=re.DOTALL)
    try:
        j = json.loads(clean)
    except Exception as e:
        return {"success": False, "error": "格式不对：不是有效的 JSON（%s）" % str(e)[:70]}

    entries = []
    if isinstance(j, dict):
        if isinstance(j.get('api_site'), dict):
            # 经典 config.json: api_site 字典, 每条 {name, api}
            entries = [v for v in j['api_site'].values() if isinstance(v, dict)]
        elif isinstance(j.get('sites'), list):
            entries = [v for v in j['sites'] if isinstance(v, dict)]
        elif isinstance(j.get('settings'), dict):
            # kn.json 这种 App 格式: settings.sources / settings.premiumSources, 地址字段叫 baseUrl
            st = j['settings']
            entries = [v for k in ('sources', 'premiumSources') for v in (st.get(k) or [])
                       if isinstance(v, dict)]
            for e in entries:
                if not e.get('api') and e.get('baseUrl'):
                    e['api'] = e['baseUrl']   # baseUrl 当 api 用
                # premiumSources / 名字带🔞 都算成人, 打标记供搜索时过滤
                if str(e.get('group', '')).lower() in ('premium', 'adult') or e.get('is_adult') is True:
                    e['is_adult'] = True
        elif j.get('api'):
            entries = [j]
    elif isinstance(j, list):
        entries = [v for v in j if isinstance(v, dict)]

    if not entries:
        return {"success": False, "error": "JSON 格式正确，但没找到源列表（需要 api_site 字典 / sites 数组 / settings.sources）"}

    added = []
    skipped = []
    sources = load_sources()
    for site in entries:
        name = str(site.get('name', '')).strip()
        api  = str(site.get('api', '')).strip()
        if name_prefix and name:
            name = str(name_prefix).strip() + name   # 自定义名称前缀
        if not name or not api:
            skipped.append("缺 name/api")
            continue
        # 成人源照常导入, 只打标记; 搜索时才按开关过滤(开关不写配置文件)
        adult_flag = site.get('is_adult') is True or '🔞' in name
        if str(site.get('type', 0)) == '3':
            skipped.append(name + ": type=3 爬虫源跳过")
            continue
        if str(site.get('searchable', 1)) in ('0', 'false', 'False'):
            skipped.append(name + ": 不可搜索")
            continue
        # 推断搜索/详情接口(与 import_subscription 一致)
        # 【关键】search_url 必须含 {keyword} 占位符, 否则搜索时关键词进不了 URL,
        # 等于每次都在拉列表首页 → 手机能搜而网页搜不到。
        if '{keyword}' in api or 'wd=' in api or 'keyword' in api.lower():
            su = api if '{keyword}' in api else api + '{keyword}'
            du = api.replace('{keyword}', '').replace('wd=', 'ids=').replace('keyword=', 'ids=')
        elif 'ac=' in api:
            # api 已带 ac=list / ac=detail, 但没有搜索词: 补一个 wd={keyword}
            su = api.replace('ac=detail', 'ac=list') if 'ac=detail' in api else api
            sep = '&' if '?' in su else '?'
            su = f"{su}{sep}wd={{keyword}}"
            du = api.replace('ac=list', 'ac=detail') if 'ac=list' in api else api
            du = du.split('{keyword}')[0] + '{id}' if 'wd=' in du else f"{du}{sep}ids={{id}}"
        else:
            sep = '&' if '?' in api else '?'
            su = f"{api}{sep}ac=list&wd={{keyword}}"
            du = f"{api}{sep}ac=detail&ids={{id}}"
        if any(x.get('search_url') == su or x.get('name') == name for x in sources + added):
            skipped.append(name + ": 已存在")
            continue
        if len(sources) + len(added) >= MAX_SOURCES:
            skipped.append(name + f": 达{MAX_SOURCES}个上限")
            break
        new_src = {
            "id": "src_" + _gen_id(),
            "name": name,
            "enabled": True,
            "search_url": su,
            "detail_url": du,
            "timeout": 10,
        }
        if adult_flag:
            new_src["is_adult"] = True   # 打标记, 搜索时按开关过滤
        added.append(new_src)
    sources.extend(added)
    save_sources(sources)
    return {
        "success": True,
        "imported": len(added),
        "skipped_count": len(skipped),
        "skipped": skipped[:20],
        "message": "导入完成：新增 %d 个源，跳过 %d 个（爬虫/不可搜索/重复）" % (len(added), len(skipped)),
    }

# ============= 配置管理 =============
def _clean_uci_value(val):
    """去掉 UCI show/get 值外层成对的单/双引号。

    uci show 输出恒为 key='value', split('=') 后 val 自带一层引号;
    旧版 save_config 又把带引号的值 uci set 回去, 引号逐层累积
    ('/mnt/sdb1/downloads' -> ''/mnt/sdb1/downloads'')。
    这里循环剥离成对引号, 得到干净的裸值。只剥首尾成对同种引号,
    不会误伤路径里的正常字符。"""
    if val is None:
        return ''
    s = str(val).strip()
    while len(s) >= 2 and s[0] == s[-1] and s[0] in ("'", '"'):
        s = s[1:-1].strip()
    return s

def _safe_bind_host(host):
    """bind 前最后一道防线: host 只要不是干净的 IPv4/合法主机名, 一律回退 127.0.0.1。

    socket.gaierror [Errno -3] Try again 的真凶就是 getaddrinfo 拿到了带引号/空白/乱码的
    host(历史 UCI 污染)。哪怕前面的清洗漏了, 这里也保证后端一定能起来, 不再 crash loop。
    """
    s = _clean_uci_value(host)
    # 只接受: 纯 IPv4 数字点分 / localhost / 纯字母数字点横线域名
    if re.fullmatch(r'[0-9]{1,3}(?:\.[0-9]{1,3}){3}', s):
        try:
            socket.inet_aton(s)   # 排除 999.999.999.999 这种假 IP
            return s
        except OSError:
            return '127.0.0.1'
    if s == 'localhost' or re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9.\-]*', s):
        return s
    return '127.0.0.1'

def read_config():
    global config
    try:
        result = subprocess.run(
            ["uci", "show", "videodownload"],
            capture_output=True, text=True, timeout=5
        )
        if result.returncode == 0:
            for line in result.stdout.strip().split('\n'):
                if '=' in line:
                    key, val = line.split('=', 1)
                    parts = key.split('.')
                    # uci show 首行是 section 声明(videodownload.main=videodownload),
                    # 只有两段; 真正的配置项是三段(config.section.option)。
                    # 必须跳过声明行, 否则会把 main 读成配置项, save_config 再写回成
                    # option main 'videodownload' —— 这正是脏配置多出那行的来源。
                    if len(parts) >= 3:
                        config[parts[-1]] = _clean_uci_value(val)
    except Exception:
        pass
    
    config.setdefault('download_path', DEFAULT_DOWNLOAD_PATH)
    config.setdefault('api_port', '8899')
    config.setdefault('api_host', '127.0.0.1')
    config.setdefault('auto_start', '1')
    config.setdefault('ffmpeg_threads', '2')
    config.setdefault('download_mode', 'limited')       # serial=一集一集 / limited=限N集 / all=全部一起
    config.setdefault('max_concurrent_downloads', '3')  # limited 模式同时下载数, 用户可填 1-99（99 是上限, 不是推荐值）
    # 历史字段名 tmp_cache_size, 现在表示"下载缓存上限"(MB), 路径跟随下载目录/.vdcache。
    # HLS 分片落下载盘缓存目录, 按此上限控制残留; 每集合并后临时目录必删。
    # 留空用默认 256MB。缓存跟成品在同一块硬盘, 不占运行内存, 也不进 /usr/videodownload。
    config.setdefault('tmp_cache_size', '')
    # 严格匹配: 搜索结果按关键词做本地相关性过滤, 默认开启; 0=关掉(显示源站全部结果)
    config.setdefault('strict_match', '1')
    # 匹配精度: 搜索页下拉条选择(0=关闭过滤/0.5~1.0), 写进 UCI 配置, 重装恢复后上次选择还在
    config.setdefault('match_ratio', '0.8')
    # 注意: include_adult 故意不进 UCI/配置文件。它是"当前这次搜索"的临时开关,
    # 只由前端搜索页复选框传给 /api/search, 页面刷新后自动恢复不勾选。
    config.pop('include_adult', None)
    return config

def save_config():
    """写回 UCI 配置, 返回 (success, error_msg)"""
    try:
        # 确保 section 存在
        r = subprocess.run(["uci", "show", "videodownload.main"],
                           capture_output=True, text=True, timeout=5)
        if r.returncode != 0:
            subprocess.run(["uci", "set", "videodownload.main=videodownload"],
                           capture_output=True, timeout=5)
        # 清掉旧版本可能写入的残留:
        # - include_adult: 只存在于当前搜索请求, 不持久化
        # - main: 旧版 read_config 误把 section 声明读成配置项, save_config 写回的伪 option
        for bad_key in ('include_adult', 'main'):
            subprocess.run(["uci", "delete", f"videodownload.main.{bad_key}"],
                           capture_output=True, text=True, timeout=5)
        for key, val in config.items():
            if key in ('include_adult', 'main'):
                continue
            # 写回前再清洗一次: 杜绝把外层引号uci set回去造成逐层累积
            clean_val = _clean_uci_value(val)
            r = subprocess.run(
                ["uci", "set", f"videodownload.main.{key}={clean_val}"],
                capture_output=True, text=True, timeout=5
            )
            if r.returncode != 0:
                return False, f"uci set {key} 失败: {r.stderr.strip()}"
        r = subprocess.run(["uci", "commit", "videodownload"],
                           capture_output=True, text=True, timeout=5)
        if r.returncode != 0:
            return False, f"uci commit 失败: {r.stderr.strip()}"
        return True, ""
    except Exception as e:
        return False, str(e)

def ensure_dir(path):
    if path and not os.path.exists(path):
        os.makedirs(path, exist_ok=True)
    return path

def cleanup_temp_dir(path):
    """清理每集下载的临时目录(下载盘 .vdcache 或剧集目录), 合并完成后必删。"""
    if not path:
        return
    try:
        shutil.rmtree(path)
        print(f"[临时目录🧹] 已清理: {path}")
    except FileNotFoundError:
        pass
    except Exception as e:
        # 清理失败不能影响任务结果, 但要在日志里留痕, 方便排查残留
        print(f"[临时目录⚠️] 清理失败: {path} ({e})")

def cleanup_stale_dl_temp():
    """服务启动时清掉上次崩溃/强杀残留的 .vdparts-* 目录 (缓存目录 + 下载盘都扫)。"""
    roots = [get_dl_cache_dir(),
             str(config.get('download_path', DEFAULT_DOWNLOAD_PATH) or DEFAULT_DOWNLOAD_PATH)]
    removed = 0
    for root in roots:
        if not os.path.isdir(root):
            continue
        try:
            for cur, dirs, _files in os.walk(root):
                for d in list(dirs):
                    if d.startswith('.vdparts-'):
                        cleanup_temp_dir(os.path.join(cur, d))
                        dirs.remove(d)
                        removed += 1
        except Exception as e:
            print(f"[临时目录⚠️] 启动扫描失败: {root} ({e})")
    if removed:
        print(f"[临时目录🧹] 启动清理残留 {removed} 个")

# ============= 下载分片缓存(跟随下载目录) + 封面缓存占用管理 =============
DEFAULT_DL_CACHE_MB = 256    # 下载缓存默认上限(用户可配 tmp_cache_size, 1-4096)
DEFAULT_PIC_CACHE_MB = 32    # 封面缓存内部固定上限, 不再暴露给用户设置

def _dir_used_bytes(path):
    """统计目录占用字节数 (下载缓存/封面缓存通用)。"""
    total = 0
    try:
        for root, _dirs, files in os.walk(path):
            for fn in files:
                try:
                    total += os.path.getsize(os.path.join(root, fn))
                except OSError:
                    pass
    except Exception:
        pass
    return total

def _dl_cache_limit_mb():
    """下载缓存上限(MB); 留空/非法返回默认 256。"""
    v = str(config.get('tmp_cache_size', '') or '').strip().strip("'\"")
    if v.isdigit():
        n = int(v)
        if 1 <= n <= 4096:
            return n
    return DEFAULT_DL_CACHE_MB

def get_dl_cache_info():
    """返回下载缓存占用/上限/目录, 供前端展示。缓存跟随下载盘, 不进 /usr/videodownload。"""
    cache_dir = get_dl_cache_dir()
    return {"current_mb": round(_dir_used_bytes(cache_dir) / 1024 / 1024, 2),
            "limit_mb": _dl_cache_limit_mb(),
            "path": cache_dir}

def get_pic_cache_info():
    """封面缓存占用/固定上限 (兼容旧前端字段)。"""
    return {"current_mb": round(_dir_used_bytes(PIC_CACHE_DIR) / 1024 / 1024, 2),
            "limit_mb": DEFAULT_PIC_CACHE_MB}

def pick_dl_temp_dir(task_id, target_dir):
    """选本集分片临时目录: 默认下载盘/.vdcache, 缓存超上限则放剧集目录。返回 (path, in_cache)。"""
    cache_dir = get_dl_cache_dir()
    try:
        if _dir_used_bytes(cache_dir) < _dl_cache_limit_mb() * 1024 * 1024:
            return os.path.join(cache_dir, '.vdparts-' + task_id), True
    except Exception:
        pass
    return os.path.join(target_dir, '.vdparts-' + task_id), False

def enforce_pic_cache_limit():
    """封面缓存超过固定上限时, 按修改时间从旧到新删。返回删除个数。"""
    limit_bytes = DEFAULT_PIC_CACHE_MB * 1024 * 1024
    try:
        entries = []
        for root, _dirs, files in os.walk(PIC_CACHE_DIR):
            for fn in files:
                fp = os.path.join(root, fn)
                try:
                    st = os.stat(fp)
                    entries.append((st.st_mtime, os.path.getsize(fp), fp))
                except OSError:
                    pass
        total = sum(e[1] for e in entries)
        if total <= limit_bytes:
            return 0
        entries.sort()  # 最旧优先
        removed = 0
        for _mtime, size, fp in entries:
            try:
                os.remove(fp)
                removed += 1
                total -= size
            except OSError:
                continue
            if total <= limit_bytes:
                break
        return removed
    except Exception:
        return 0

def apply_dl_cache_limit(size_mb=None):
    """保存配置后调用: 校验下载缓存上限。返回 (success, msg)。"""
    if size_mb is not None:
        v = str(size_mb).strip().strip("'\"")
        if v and (not v.isdigit() or not (1 <= int(v) <= 4096)):
            return False, "下载缓存上限需在 1-4096 MB 之间, 或留空用默认"
    return True, f"下载缓存上限 {_dl_cache_limit_mb()} MB，缓存目录 {get_dl_cache_dir()}，超限后新任务分片改存剧集目录"

# ============= HTTP 工具 =============
def _ascii_url(url):
    """中文域名转 punycode (IDNA), urllib 不接受非 ASCII 主机名。

    【重要】不能用 str.encode('idna'):
      encodings/idna.py 顶部 `from unicodedata import ucd_3_2_0`,
      OpenWrt python3-light 把 unicodedata 拆成独立包(未装), 一调用就抛
      ModuleNotFoundError: No module named 'unicodedata'。
      (同 uuid / concurrent.futures / encodings-idna 的拆包坑, 已踩过多次)
      encodings/punycode.py 只 `import codecs` (python3-base 自带, 必装), 安全。
    例: https://盒子迷.top/禁止贩卖 → https://xn--i8sz35d1yr.top/%E7%A6%81%E6%AD%A2%E8%B4%A9%E5%8D%96
    """
    try:
        p = urlparse(url)
        if not p.netloc:
            return url
        host = p.netloc.split('@')[-1].split(':')[0]   # 去掉 userinfo/端口
        # 逐标签 punycode: 纯 ASCII 标签原样, 非 ASCII 标签加 xn-- 前缀
        labels = []
        for lab in host.split('.'):
            if not lab or lab.isascii():
                labels.append(lab)
            else:
                labels.append('xn--' + lab.encode('punycode').decode('ascii'))
        ascii_host = '.'.join(labels)
        netloc = p.netloc.replace(host, ascii_host)
        # 路径和 query 里的中文都要百分号编码(纯ASCII域名的 query 也可能有中文, 如 &b=欧歌)
        path = urllib.parse.quote(p.path, safe='/%=?&:+,~#{}')
        query = urllib.parse.quote(p.query, safe='=%&:+,~#?/{}')
        return urllib.parse.urlunparse((p.scheme, netloc, path, p.params, query, p.fragment))
    except Exception:
        return url

def _absolute_image_url(pic, base_url):
    """把采集站给的封面地址补成绝对 URL: //host/x → https://host/x; /x → 以源 API 域名为基准。"""
    pic = str(pic or '').strip()
    if not pic:
        return ''
    if pic.startswith('//'):
        return 'https:' + pic
    p = urlparse(pic)
    if p.scheme and p.netloc:
        return pic
    try:
        b = urlparse(str(base_url or ''))
        if b.scheme and b.netloc:
            return urllib.parse.urljoin(b.scheme + '://' + b.netloc + '/', pic)
    except Exception:
        pass
    return pic

def http_get(url, timeout=12, headers=None):
    """通用抓取: 委托给 http_get_ex(含缺 ssl 时 curl/wget 回退), 只取文本、吞掉错误。
    所有调用点(源测试/订阅导入/m3u8 下载)因此统一具备 OpenWrt 缺 ssl 的兜底能力。"""
    text, _err = http_get_ex(url, timeout=timeout, headers=headers)
    return text

def _http_get_via_bin(url, timeout=12, headers=None):
    """Python 缺 ssl 模块(urlopen 报 unknown url type: https)时, 回退系统 curl/wget 抓取。
    curl/wget 自带 TLS, 与 Python ssl 无关 —— 这是 OpenWrt python3-light 缺 ssl 时的唯一出路。
    返回 (text, err)。"""
    ua = (headers or {}).get('User-Agent', 'Mozilla/5.0')
    u = _ascii_url(url)
    # curl 优先(https 支持最好), 其次 wget; -k/--no-check-certificate 忽略影视站证书问题
    candidates = [
        ['curl', '-sSL', '-k', '--max-time', str(timeout), '-A', ua, u],
        ['wget', '-qO-', '-T', str(timeout), '--no-check-certificate', '-U', ua, u],
        ['wget', '-qO-', '-T', str(timeout), '-U', ua, u],
    ]
    last_err = ''
    for cmd in candidates:
        try:
            r = subprocess.run(cmd, capture_output=True, timeout=timeout + 5)
            if r.returncode == 0 and r.stdout:
                return r.stdout.decode('utf-8', errors='ignore'), ''
            errtxt = (r.stderr or b'').decode('utf-8', errors='ignore').strip().replace('\n', ' ')[:80]
            last_err = cmd[0] + ' rc=' + str(r.returncode) + ' ' + errtxt
        except FileNotFoundError:
            last_err = cmd[0] + ': not found'
        except subprocess.TimeoutExpired:
            last_err = cmd[0] + ': timeout'
        except Exception as e:
            last_err = cmd[0] + ': ' + type(e).__name__ + ' ' + str(e)[:60]
    return None, (last_err or 'curl/wget 均不可用')

def http_get_ex(url, timeout=12, headers=None):
    """返回 (text_or_None, error_str), 不吞错误 —— 供搜索诊断用。
    OpenWrt python3-light 缺 ssl 模块时 urllib 报 unknown url type: https —— 回退系统
    curl/wget(自带 TLS)抓取。ssl 可用时先正常验证, 失败再用 unverified context 重试一次。
    """
    if headers is None:
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36',
            'Accept': 'application/json, text/plain, */*',
            'Referer': urlparse(_ascii_url(url)).scheme + '://' + urlparse(_ascii_url(url)).netloc + '/',
        }
    has_ssl = True
    try:
        import ssl as _ssl
    except Exception:
        has_ssl = False
    is_https = _ascii_url(url).lower().startswith('https://')
    # 缺 ssl 且是 https: urllib 必然失败, 直接走系统 curl/wget, 省得白试
    if not has_ssl and is_https:
        return _http_get_via_bin(url, timeout, headers)
    # 有 ssl: 先验证一次。注意 context 必须经 HTTPSHandler 传入。
    last_err = ''
    if has_ssl:
        try:
            req = urllib.request.Request(_ascii_url(url), headers=headers)
            _handlers = [urllib.request.ProxyHandler({})]   # 禁用环境变量代理
            _opener = urllib.request.build_opener(*_handlers)
            with _opener.open(req, timeout=timeout) as resp:
                return resp.read().decode('utf-8', errors='ignore'), ''
        except urllib.error.URLError as e:
            _reason = getattr(e, 'reason', None)
            last_err = 'URLError(' + repr(_reason) + ')'
        except Exception as e:
            last_err = type(e).__name__ + ': ' + (repr(str(e)[:120]))
    # https 失败: 直接用系统 curl 重试(它忽略证书且连接快), 不再用 urllib unverified 再等一个 timeout。
    # 这样单源最坏 timeout(urllib) + timeout(curl) 而非 2×urllib + N×curl, 显著缩短搜索耗时。
    if is_https:
        _t, _e = _http_get_via_bin(url, timeout, headers)
        if _t is not None:
            return _t, ''
        last_err = last_err + ' | bin回退: ' + _e
    return None, (last_err or '请求失败')

def download_binary_to_file(url, dest, timeout=30):
    """
    二进制下载(ts 分片/直链)直接落盘, 不经过文本 decode/encode —— 旧代码用 http_get
    的 utf-8 解码再 latin-1 编码会把 TS 字节弄坏, 这里彻底避开。
    优先系统 curl/wget(自带 TLS, OpenWrt 缺 ssl 时也能用), 最后才回退 urllib。
    返回 (ok, err)。
    """
    ensure_dir(os.path.dirname(dest))
    u = _ascii_url(url)
    ua = 'Mozilla/5.0'
    last_err = ''
    cmds = [
        ['curl', '-sSL', '-k', '--max-time', str(timeout), '-A', ua, '-o', dest, u],
        ['wget', '-q', '-T', str(timeout), '--no-check-certificate', '-U', ua, '-O', dest, u],
        ['wget', '-q', '-T', str(timeout), '-U', ua, '-O', dest, u],
    ]
    for cmd in cmds:
        try:
            if os.path.exists(dest):
                os.remove(dest)
            r = subprocess.run(cmd, capture_output=True, timeout=timeout + 5)
            if r.returncode == 0 and os.path.exists(dest) and os.path.getsize(dest) > 0:
                return True, ''
            last_err = cmd[0] + ' rc=' + str(r.returncode)
        except FileNotFoundError:
            last_err = cmd[0] + ': not found'
        except subprocess.TimeoutExpired:
            last_err = cmd[0] + ': timeout'
        except Exception as e:
            last_err = cmd[0] + ': ' + str(e)[:60]
    try:
        req = urllib.request.Request(u, headers={'User-Agent': ua, 'Accept': '*/*'})
        with urllib.request.urlopen(req, timeout=timeout) as resp, open(dest, 'wb') as f:
            shutil.copyfileobj(resp, f, 65536)
        if os.path.exists(dest) and os.path.getsize(dest) > 0:
            return True, ''
    except Exception as e:
        last_err = (last_err + ' | urllib: ' + str(e)[:60]).strip(' |')
    try:
        if os.path.exists(dest):
            os.remove(dest)
    except Exception:
        pass
    return False, (last_err or '下载失败')

def fetch_image_bytes(url, timeout=12, force=False):
    """下载封面图片(二进制), 返回 (data, mime, err)。

    浏览器直连采集站图片常因 DNS/证书/网络失败, 由路由器代为抓取。
    带磁盘缓存: 同一 URL 只下载一次, 刷新页面后封面秒出。
    force=True: 仅用于单张"刷新封面", 跳过该 URL 的旧缓存重新抓并覆盖, 不影响其它图。
    """
    if not url:
        return None, None, 'empty url'
    try:
        p = urlparse(_ascii_url(url))
        if p.scheme not in ('http', 'https') or not p.netloc:
            return None, None, '仅支持 http/https 图片'
    except Exception:
        return None, None, '非法图片 URL'

    def _mime(data):
        # 按文件头判类型, 认不出来的就不是图片(错误页/空响应直接丢弃)。
        # 不再用"大于 200 字节"这种粗暴门槛: 合法的小 GIF/PNG 之前会被误杀。
        if data[:8].startswith(b'\x89PNG\r\n\x1a\n'):
            return 'image/png'
        if data[:3] == b'GIF':
            return 'image/gif'
        if data[:4] == b'RIFF' and data[8:12] == b'WEBP':
            return 'image/webp'
        if data[:3] == b'\xff\xd8\xff':
            return 'image/jpeg'
        if data[:2] == b'BM':
            return 'image/bmp'
        return None

    try:
        os.makedirs(PIC_CACHE_DIR, exist_ok=True)
    except Exception:
        pass
    key = hashlib.md5(_ascii_url(url).encode('utf-8')).hexdigest()
    cached = os.path.join(PIC_CACHE_DIR, key)
    # force=单张刷新: 删掉这一张的旧缓存重新抓, 其它缓存一概不动
    if force:
        try:
            if os.path.exists(cached):
                os.remove(cached)
        except OSError:
            pass
    if os.path.exists(cached):
        try:
            with open(cached, 'rb') as f:
                data = f.read()
            if data and _mime(data):
                return data, _mime(data), ''
            # 旧版本可能把 >200B 的错误页当图片缓存了, 判定非图片就删掉重抓
            if data:
                try:
                    os.remove(cached)
                except OSError:
                    pass
        except Exception:
            pass

    u = _ascii_url(url)
    ua = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36'
    tmp = cached + '.tmp'
    last_err = ''
    cmds = [
        ['curl', '-sSL', '-k', '--max-time', str(timeout), '-A', ua, '-o', tmp, u],
        ['wget', '-q', '-T', str(timeout), '--no-check-certificate', '-U', ua, '-O', tmp, u],
    ]
    for cmd in cmds:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
            r = subprocess.run(cmd, capture_output=True, timeout=timeout + 5)
            if r.returncode == 0 and os.path.exists(tmp):
                with open(tmp, 'rb') as f:
                    data = f.read()
                # 认文件头而不是字节数: 小 GIF/PNG 也能用, 错误页即使很大也丢掉
                mime = _mime(data)
                if mime:
                    try:
                        os.replace(tmp, cached)
                    except Exception:
                        pass
                    # 封面缓存写盘后按上限清理最旧文件, 防止长期使用时占满 /usr/videodownload 的 flash
                    try:
                        enforce_pic_cache_limit()
                    except Exception:
                        pass
                    return data, mime, ''
                last_err = '非图片内容(%d B)' % len(data)
            else:
                last_err = cmd[0] + ' rc=' + str(r.returncode)
        except FileNotFoundError:
            last_err = cmd[0] + ': not found'
        except subprocess.TimeoutExpired:
            last_err = cmd[0] + ': timeout'
        except Exception as e:
            last_err = cmd[0] + ': ' + type(e).__name__ + ' ' + str(e)[:60]
    return None, None, (last_err or '图片下载失败')

def clear_pic_cache(urls=None):
    """清封面缓存: 传 urls 只清这些图; 不传则全清。返回 (removed, total_left)。"""
    removed = 0
    try:
        targets = set()
        for u in (urls or []):
            if not u:
                continue
            try:
                key = hashlib.md5(_ascii_url(str(u)).encode('utf-8')).hexdigest()
            except Exception:
                key = hashlib.md5(str(u).encode('utf-8')).hexdigest()
            targets.add(key)
        if os.path.isdir(PIC_CACHE_DIR):
            for fn in os.listdir(PIC_CACHE_DIR):
                base = fn[:-4] if fn.endswith('.tmp') else fn
                # 带 urls 时只清这些 URL 的缓存和残留 tmp; 不带 urls 则全清
                if fn.endswith('.tmp') or not urls or base in targets:
                    fp = os.path.join(PIC_CACHE_DIR, fn)
                    if os.path.isfile(fp):
                        try:
                            os.remove(fp)
                            removed += 1
                        except OSError:
                            pass
    except Exception as e:
        print(f"[封面缓存⚠️] 清理失败: {e}")
    try:
        total = len(os.listdir(PIC_CACHE_DIR))
    except Exception:
        total = 0
    return removed, total

def http_post(url, data):
    try:
        req = urllib.request.Request(
            _ascii_url(url),
            data=json.dumps(data).encode('utf-8'),
            headers={'Content-Type': 'application/json'},
            method='POST'
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.read().decode('utf-8', errors='ignore')
    except Exception as e:
        print(f"HTTP POST error: {e}")
        return None

def format_size(bytes_val):
    try:
        bytes_val = int(bytes_val)
    except (ValueError, TypeError):
        return "0 B"
    for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
        if bytes_val < 1024:
            return f"{bytes_val:.1f} {unit}"
        bytes_val /= 1024
    return f"{bytes_val:.1f} PB"

def safe_filename(name):
    return re.sub(r'[\\/:*?"<>|]', '_', str(name))[:120]

def extract_real_video_url(url):
    """从采集站的畸形播放串里提取真正的视频地址。

    有些采集站(如 hsck/hwzcfz 系)的 play_url 会混入线路分组符, 例如:
        https://share.xxx/Pj4Nr5FW$$$正片$https://real.xxx/index.m3u8
        $$正片$https://real.xxx/index.m3u8
        正片$https://real.xxx/index.m3u8
    整串直接传给 ffmpeg 会报 "Invalid data found when processing input"。
    这里只在检测到分组特征($$$ / $$ / $后中文 / 中文$http)时才提取,
    从串里找出所有 http(s) 地址, 优先返回 .m3u8/hls 的, 否则第一个。
    干净单地址(含带 $ 的签名 ?sign=a$b)原样返回, 绝不影响正常下载。"""
    if not url:
        return url
    url = str(url).strip()
    grouped = ('$$$' in url or '$$' in url
               or re.search(r'\$[\u4e00-\u9fff]', url)
               or re.search(r'[\u4e00-\u9fff]\$https?://', url))
    if not grouped:
        return url
    cands = re.findall(r'https?://[^\s\$#\u4e00-\u9fff]+', url)
    if not cands:
        return url
    for c in cands:
        cl = c.lower()
        if '.m3u8' in cl or '/hls' in cl:
            return c
    return cands[0]

def is_m3u8_url(url):
    if not url:
        return False
    ul = url.lower()
    return '.m3u8' in ul or 'hls' in ul

def resolve_share_page_m3u8(url):
    """若干采集站给的是分享页(HTML)而非真实视频地址, 如非凡资源:
       https://vip.ffzy-play.com/share/xxx 页面里藏 const url="/xxx/index.m3u8?sign=.."
       这里请求一次: 若是 HTML 且能提取到 m3u8, 转成绝对 URL 返回; 否则原样返回。
       任何异常/超时都退回原 URL, 绝不影响正常直链下载。"""
    # 先拆畸形播放串(线路分组符 $$$ / 正片$ 等), 否则 is_m3u8_url 会被串里的 .m3u8 骗过,
    # 把整串当地址扔给 ffmpeg → "Invalid data found"。
    url = extract_real_video_url(url)
    if not url or is_m3u8_url(url):
        return url
    p = urlparse(url).path.lower()
    # 明显是媒体直链就不探测, 避免对大文件发多余请求
    if any(p.endswith(ext) for ext in ('.mp4','.mkv','.avi','.flv','.ts','.webm','.mov','.m4v','.rmvb')):
        return url
    try:
        txt, err = http_get_ex(url, timeout=12)
        if not txt or err:
            return url
        head = txt[:3000].lower()
        if '<html' not in head and '<!doctype' not in head:
            return url   # 不是 HTML, 原样(可能是直链二进制被当文本)
        m = re.search(r'''(?:const\s+url|var\s+url|let\s+url|url|src)\s*[:=]\s*["']([^"']+\.m3u8[^"']*)["']''',
                      txt, re.I)
        if not m:
            return url
        real = m.group(1).replace('\\/', '/')
        pu = urlparse(url)
        if real.startswith('//'):
            real = pu.scheme + ':' + real
        elif real.startswith('/'):
            real = pu.scheme + '://' + pu.netloc + real
        elif not real.startswith('http'):
            real = pu.scheme + '://' + pu.netloc + '/' + real
        print(f"  🔗 分享页解析出 m3u8: {real[:100]}")
        return real
    except Exception:
        return url

# ============= 多源并发搜索 =============
# 匹配严格度档位: 关键词字符在片名中的最低命中比例, 由搜索页下拉条传入(ratio 参数)。
# 0 = 关闭过滤(全部显示); 0.5 宽松 / 0.6 / 0.7 标准 / 0.8 推荐 / 0.9 严格 / 1.0 极严(必须每个字都命中)。
# 前端每次搜索带 &ratio=, 后端按该档过滤; 不传时用默认 0.8。
RELEVANCE_MIN_RATIO = 0.8          # 默认值(前端未传 ratio 时)
VALID_RATIOS = [0, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0]

def _parse_ratio(value, default=RELEVANCE_MIN_RATIO):
    """把前端传来的 ratio 参数解析成合法档位, 非法/空 → 默认。"""
    try:
        r = float(value)
    except (TypeError, ValueError):
        return default
    # 就近吸附到合法档位, 避免 0.75 这种中间值造成行为不直观
    return min(VALID_RATIOS, key=lambda x: abs(x - r))

# 片名里的"合法标注": 集数/画质/版本/年份/季部 —— 这些不算蹭字, 剥掉后再比关键词。
# 关键: 旧逻辑只看"字在不在"(set 命中), "狂飙突进/狂飙兄弟"每个字都沾, 调到1.0照样放行。
# 新逻辑把后缀剥掉, 剩下多出来的字才是真·蹭字, 按档位容忍度分级拦截。
_TITLE_NOISE = re.compile(
    r'(第?\d{1,4}集?|全\d*集?|全集|大结局|完结|hd|4k|1080p|720p|bd|tc|ts|'
    r'国语|粤语|中字|完整版|电影版|剧场版|20\d{2}|第[一二三四五六七八九十\d]+[季部集])'
)

def _strip_title_noise(n):
    """反复剥掉片名里的集数/画质/版本等标注, 直到不再变化。"""
    prev = None
    while prev != n:
        prev = n
        n = _TITLE_NOISE.sub('', n)
    return n

def _relevance_ok(name, keyword, ratio=None):
    """本地相关性过滤(2026-12-11 重写): 从"字符命中率"改成"连续命中 + 蹭字增量"。

    旧算法两个死结(导致调到1.0仍混进一堆蹭字片):
      1. `k in n` 无条件放行 → "狂飙突进/狂飙兄弟"只要以关键词开头就永远通过;
      2. `set` 命中率 → "飙车狂人"含狂/飙两字(顺序反)也算100%。

    新算法:
      - 关键词连续命中片名时, 先剥掉"第1集/HD/全集/2019电影版"等合法标注,
        剩下多出来的实字数 = 蹭字增量, 按档位容忍度判断(1.0 零容忍);
      - 关键词没连续命中时, 用"最长连续匹配块 / 关键词长度"分级, 散字反序不再算命中;
      - 片名是关键词的一段(用户搜长句)仍通过。

    ratio: 0=关闭(上层已跳过), 0.5宽松 ~ 1.0极严; None=用默认 0.8。
    只按名字判断, 不改源站数据。"""
    if not keyword:
        return True
    if ratio is None:
        ratio = RELEVANCE_MIN_RATIO
    def norm(s):
        # isalnum 对中文/数字/字母都 True, 空格标点 False —— 顺手去掉空格和标点
        return ''.join(ch for ch in str(s or '').lower() if ch.isalnum())
    n = norm(name)
    k = norm(keyword)
    if not n:
        return False
    if not k:
        return True
    # 1. 关键词连续命中片名: 同剧可能性高, 但要查蹭字增量
    if k in n:
        core = _strip_title_noise(n).replace(k, '', 1)
        extra = len(core)   # 剥掉合法标注后, 关键词之外真正多出来的字
        if extra == 0:
            return True     # 完全一致(或只差集数/画质), 任何档都通过
        tol = {0.5: 99, 0.6: 8, 0.7: 5, 0.8: 3, 0.9: 1, 1.0: 0}.get(ratio, 3)
        return extra <= tol
    # 2. 片名是关键词的一部分(用户搜"狂飙全集"而片名"狂飙") → 通过
    if n in k:
        return True
    # 3. 关键词没连续命中: 用最长连续块占比, 散字/反序不算
    L = len(k)
    best = 0
    for i in range(L):
        for j in range(i + 1, L + 1):
            if k[i:j] in n:
                best = max(best, j - i)
    block = best / L if L else 0
    if ratio == 0:
        return True
    if ratio <= 0.5:
        return block >= 0.5
    if ratio <= 0.7:
        return block >= 0.7
    if ratio <= 0.9:
        return block >= 0.9
    return False   # 1.0: 必须连续完整命中(已在第1步处理)

def search_from_source(src, keyword):
    """从单个源搜索。返回 (results, err): err 非空时前端诊断直接显示原因。"""
    url = src['search_url'].replace('{keyword}', urllib.parse.quote(keyword))
    # 单源超时硬上限 5 秒: 影视采集站正常 3 秒内响应; 卡住的源快速放弃, 不让搜索整体拖死。
    # 网页(LuCI curl 代理)有 30 秒上限, 必须让多源并发搜索在 30 秒内返回。
    timeout = min(int(src.get('timeout', 5) or 5), 5)

    data, err = http_get_ex(url, timeout=timeout)
    if err or not data:
        return [], (err or '空响应')

    try:
        j = json.loads(data)
        # 兼容多种格式
        vod_list = j.get('list') or j.get('vod') or j.get('data', {}).get('list') or []
    except Exception as e:
        return [], ('JSON解析失败: ' + str(e)[:60])

    if not vod_list:
        # 有响应但无数据: 把 code/msg 带出来, 区分"搜索无结果"和"接口返回异常"
        code = j.get('code', '')
        msg = j.get('msg', '')
        return [], ('返回空列表 (code=%s msg=%s)' % (code, msg))

    results = []
    for item in vod_list:
        results.append({
            'vod_id': str(item.get('vod_id', item.get('id', ''))),
            'name': item.get('vod_name', item.get('name', '')),
            'type': item.get('type_name', item.get('type', '')),
            'remarks': item.get('vod_remarks', ''),
            'year': str(item.get('vod_year', '')),
            'area': item.get('vod_area', ''),
            'director': item.get('vod_director', ''),
            'actor': item.get('vod_actor', ''),
            'pic': _absolute_image_url(item.get('vod_pic', ''), src.get('search_url', '')),
            'source_id': src['id'],
            'source_name': src['name'],
            'score': item.get('vod_score', ''),
        })
    return results, ''

def search_video(keyword, source_ids=None, include_adult=False, match_ratio=None):
    """
    多源并发搜索
    source_ids: 指定从哪些源搜索，None=所有启用的源
    include_adult: 仅本次搜索有效(True=连成人源一起搜); 默认False, 不读写配置文件
    match_ratio: 匹配精度(0=关闭过滤/0.5~1.0), 由搜索页下拉条传入;
                 None=用配置文件里的 match_ratio(下拉条上次保存的选择), 配置没有才用默认0.8
    """
    if match_ratio is not None:
        ratio = _parse_ratio(match_ratio)
    else:
        ratio = _parse_ratio(config.get('match_ratio', RELEVANCE_MIN_RATIO))
    sources = get_enabled_sources()
    if source_ids:
        sources = [s for s in sources if s['id'] in source_ids]

    # 成人源统计(过滤前): 供诊断显示"勾了成人但没内容"到底是不是压根没成人源
    adult_total = sum(1 for s in sources if s.get('is_adult'))
    include_adult = bool(include_adult)

    # 成人内容过滤: 只按这次请求传来的开关决定, 不读 UCI (开关不持久化)
    if not include_adult:
        sources = [s for s in sources if not s.get('is_adult')]

    global LAST_SEARCH_DIAG
    if not sources:
        note = '没有可搜索的源: 检查源是否启用'
        if not include_adult and adult_total:
            note += '；源列表里有 %d 个成人源被跳过，勾选「🔞 搜索成人内容」再搜' % adult_total
        elif include_adult and not adult_total:
            note += '；源列表里没有任何成人源，请先到「源管理」导入带 🔞 标记的成人采集源'
        LAST_SEARCH_DIAG = {'keyword': keyword, 'enabled': 0, 'sources': [],
                            'adult_total': adult_total, 'include_adult': include_adult,
                            'note': note}
        return []

    print(f"\n🔍 搜索: {keyword} (从 {len(sources)} 个源)")
    
    all_results = []
    per_source = [[] for _ in sources]   # 每个源的结果独立存放, 避免写竞争
    diag = [{'name': s.get('name', ''),
             'url': s.get('search_url', '').replace('{keyword}', urllib.parse.quote(keyword)),
             'is_adult': bool(s.get('is_adult')),
             'count': 0, 'error': ''} for s in sources]

    # 并发搜索: 用标准库 threading, 不依赖 concurrent.futures
    # (OpenWrt python3-light 把 concurrent.futures 拆成独立包, 缺了会崩溃)
    threads = []
    def worker(idx, src):
        try:
            res, err = search_from_source(src, keyword)
            per_source[idx] = res
            diag[idx]['count'] = len(res)
            diag[idx]['error'] = err
            if res:
                print(f"  ✅ {src['name']}: {len(res)} 条")
            else:
                print(f"  ❌ {src['name']}: {err or '0条'}")
        except Exception as e:
            diag[idx]['error'] = str(e)
            print(f"  ❌ {src['name']}: {e}")

    # 全部源一次性并发: 让总耗时≈最慢单源(5s×2回退=10s), 而非分批串行累积。
    # 之前每批5个串行, 20源要4批×16s=64s, 超过LuCI网页30秒上限导致"无响应"。
    # 采集源数量有限(通常<30), 全并发不会耗尽资源。
    max_workers = len(sources)
    for start in range(0, len(sources), max_workers):
        batch = []
        for idx in range(start, min(start + max_workers, len(sources))):
            t = threading.Thread(target=worker, args=(idx, sources[idx]))
            t.start()
            batch.append(t)
        # 全局时间预算 12 秒: 所有源已同时并发, 快的源 3 秒内就返回;
        # 到 12 秒立即用已收集结果汇总, 不等慢源。保证网页(LuCI 30秒上限)稳定返回。
        import time as _time
        deadline = _time.time() + 12
        for t in batch:
            t.join(timeout=max(0.1, deadline - _time.time()))

    # 严格匹配: 按关键词做本地相关性过滤, 剔掉采集站返回的不沾边结果。
    # 默认开启; 设置里关掉后恢复原样(全部显示)。空关键词/单字不做过滤, 避免误杀。
    # 关键: 勾选成人搜索时, 成人源的片名常是"番号/缩写/英文"跟中文关键词对不上,
    # 会被这里全部剔掉, 造成"勾了成人却搜不出成人内容"。所以勾成人时对成人源跳过严格匹配。
    # 前端下拉条的 ratio 是本次搜索的精度开关: ratio=0 等价于关闭过滤; >0 则用该档过滤。
    # 设置页的 strict_match 保留为总开关(默认开), 关掉时无论 ratio 多少都不过滤。
    strict = str(config.get('strict_match', '1')) not in ('0', 'false', 'no', '')
    # 修正(2026-12-11): 原来这里带 `and not include_adult`, 导致一勾成人就把
    # 所有源(含普通源)的过滤全停了, skip_strict 那段形同虚设, 蹭字片照样混进来。
    # 正确做法: 过滤始终生效, 只对成人源单独 skip_strict(下面循环里), 普通源照常按 ratio 滤。
    strict_effective = strict and ratio > 0
    filtered_out = 0
    # 按源顺序汇总 + 去重 (同名 + 同类型算重复)
    seen = set()
    for idx, results in enumerate(per_source):
        src_adult = bool(sources[idx].get('is_adult')) if idx < len(sources) else False
        for r in results:
            # 勾成人时, 成人源的结果不过滤; 非成人源仍按严格匹配过滤
            skip_strict = include_adult and src_adult
            if strict_effective and not skip_strict and len(keyword.strip()) >= 2 \
                    and not _relevance_ok(r.get('name', ''), keyword, ratio):
                filtered_out += 1
                continue
            key = (r['name'], r['type'])
            if key not in seen:
                seen.add(key)
                all_results.append(r)

    adult_results = sum(1 for r in all_results if any(
        r.get('source_id') == s['id'] and s.get('is_adult') for s in sources))
    print(f"📊 合计: {len(all_results)} 条 (去重后" + (f", 相关性过滤 {filtered_out} 条" if strict_effective else "") + ")")
    LAST_SEARCH_DIAG = {'keyword': keyword, 'enabled': len(sources),
                        'sources': diag, 'total': len(all_results),
                        'strict': strict, 'strict_effective': strict_effective,
                        'ratio': ratio,
                        'filtered_out': filtered_out,
                        'adult_total': adult_total, 'include_adult': include_adult,
                        'adult_results': adult_results}
    return all_results

# ============= 获取详情 & 解析播放列表 =============
def get_detail(src, vod_id):
    """从指定源获取详情"""
    url = src['detail_url'].replace('{id}', str(vod_id))
    data = http_get(url, timeout=src.get('timeout', 10))
    if not data:
        return None
    try:
        j = json.loads(data)
        vod_list = j.get('list') or []
        if vod_list:
            return vod_list[0]
    except Exception:
        pass
    return None

def get_episode_lines(detail):
    """返回详情里所有播放线路 [{index,name,count}], 供前端线路切换下拉用。
    采集站常给多条线路(线路一$$$线路二 / ### 分隔), 每条都含全套剧集。
    """
    play_urls = str(detail.get('vod_play_url', '') or '')
    play_from = str(detail.get('vod_play_from', '') or '')
    if not play_urls:
        return []
    sources = play_urls.split('###')
    names = play_from.split('$$$') if play_from else []
    lines = []
    for i, seg in enumerate(sources):
        if not seg or not seg.strip():
            continue
        name = (names[i].strip() if i < len(names) and names[i].strip() else '线路%d' % (i + 1))
        count = 0
        for item in seg.split('#'):
            if '$' in item and item.split('$', 1)[1].strip():
                count += 1
        if count:
            lines.append({'index': i, 'name': name, 'count': count})
    return lines


def parse_episodes(detail, base_source, line_index=None):
    """解析详情中【某一条线路】的剧集列表。
    line_index: 指定线路; None=自动选集数最多的线路(通常最全)。
    关键: 旧版把 ### 分隔的所有线路全部展开 -> 35集变35+32=67集 -> 全选建67个任务。
    现在默认只返回一条线路, 用户可在前端下拉切换其他线路。
    """
    episodes = []
    play_from = str(detail.get('vod_play_from', '') or '')
    play_urls = str(detail.get('vod_play_url', '') or '')
    if not play_urls:
        return episodes

    sources = play_urls.split('###')
    source_names = play_from.split('$$$') if play_from else ['默认']

    # 默认选集数最多的线路(最完整), 避免多线路叠加导致集数翻倍
    if line_index is None:
        best_i, best_n = 0, -1
        for i, seg in enumerate(sources):
            n = sum(1 for item in seg.split('#') if '$' in item and item.split('$', 1)[1].strip())
            if n > best_n:
                best_i, best_n = i, n
        line_index = best_i
    try:
        line_index = int(line_index)
    except (ValueError, TypeError):
        line_index = 0
    if line_index < 0 or line_index >= len(sources):
        line_index = 0

    src_url = sources[line_index]
    src_name = source_names[line_index] if line_index < len(source_names) else '线路%d' % (line_index + 1)
    for item in src_url.split('#'):
        if '$' in item:
            ep_name, ep_url = item.split('$', 1)
            ep_url = ep_url.strip()
            if ep_url:
                # 拆掉集 URL 里可能残留的线路分组符(如 $$$正片$), 前端拿到的就是干净 m3u8
                ep_url = extract_real_video_url(ep_url)
                episodes.append({
                    'source': src_name,
                    'name': ep_name.strip(),
                    'url': ep_url,
                    'is_m3u8': is_m3u8_url(ep_url),
                    'base_source': base_source,
                    'line': line_index,
                })

    return episodes

# ============= FFmpeg 全自动合成下载 (核心) =============
def find_ffmpeg():
    """
    查找 ffmpeg 可执行文件, 返回绝对路径或 None。
    procd 启动的服务 PATH 往往很精简, 而且用户可能用 `opkg install ffmpeg --dest /mnt/sda1`
    把 ffmpeg 装到 U 盘, 此时光靠 `ffmpeg` 这个命令名找不到。
    """
    # 1) 先查 PATH
    try:
        p = shutil.which("ffmpeg")
        if p:
            return p
    except Exception:
        pass

    # 2) 常见安装路径 (含 U 盘 / overlay 场景)
    for c in ("/usr/bin/ffmpeg", "/usr/local/bin/ffmpeg", "/opt/bin/ffmpeg",
              "/overlay/usr/bin/ffmpeg", "/mnt/sda1/usr/bin/ffmpeg",
              "/mnt/sdb1/usr/bin/ffmpeg"):
        if os.path.isfile(c) and os.access(c, os.X_OK):
            return c

    # 3) 从 opkg 安装记录里找真实路径
    try:
        listfile = "/usr/lib/opkg/info/ffmpeg.list"
        if os.path.isfile(listfile):
            with open(listfile, "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    line = line.strip()
                    if (line.endswith("/ffmpeg") and os.path.isfile(line)
                            and os.access(line, os.X_OK)):
                        return line
    except Exception:
        pass

    # 4) 任意 U 盘挂载点 (opkg --dest /mnt/任意名字 都能找到)
    try:
        for pattern in ("/mnt/*/usr/bin/ffmpeg", "/mnt/*/bin/ffmpeg",
                        "/mnt/*/ffmpeg", "/opt/*/bin/ffmpeg",
                        "/overlay/usr/bin/ffmpeg", "/jffs/usr/bin/ffmpeg"):
            for c in sorted(glob.glob(pattern)):
                if os.path.isfile(c) and os.access(c, os.X_OK):
                    return c
    except Exception:
        pass

    return None


def check_ffmpeg():
    exe = find_ffmpeg()
    if not exe:
        return False
    try:
        return subprocess.run([exe, "-version"], capture_output=True, timeout=5).returncode == 0
    except Exception:
        return False

def parse_ffmpeg_progress_line(line):
    """解析 ffmpeg -progress pipe:1 输出"""
    result = {}
    if '=' in line:
        key, _, val = line.partition('=')
        result[key.strip()] = val.strip()
    return result

def format_speed(bytes_per_sec):
    try:
        bps = float(bytes_per_sec)
    except (ValueError, TypeError):
        return "0 B/s"
    for unit in ['B/s', 'KB/s', 'MB/s', 'GB/s']:
        if bps < 1024:
            return f"{bps:.1f} {unit}"
        bps /= 1024
    return f"{bps:.1f} PB/s"

def download_with_ffmpeg(m3u8_url, output_path, task_id, temp_dir=None):
    """
    FFmpeg 全自动: 下载+解密+合并TS (ffmpeg已装时走这个)

    HLS 本身就是分片协议: ffmpeg 会自动逐片下载、解密、按顺序合并成一个 TS。
    原来是直接边下边写最终文件; 现在先写进本集专用临时目录里的 .part,
    成功后原子移动到剧名目录, 再删掉临时目录 —— 满足"每集一个文件夹, 合并后删除"。
    临时目录放在下载盘同目录(不在 /usr flash, 也不在 /tmp 内存), 避免大文件挤占系统盘。
    """
    # 带 Referer: 部分 HLS 采集站校验来源, 缺 Referer 会 403。用真实地址的同域首页, 通用不出错。
    try:
        _pu = urlparse(m3u8_url)
        _referer = f"{_pu.scheme}://{_pu.netloc}/"
    except Exception:
        _referer = ""
    headers = (
        "User-Agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36\r\n"
        + (f"Referer: {_referer}\r\n" if _referer else "")
    )
    
    # 关键: 直接封装 TS, 不封装 MP4。
    # OpenWrt 的 ffmpeg 常带 h264_v4l2m2m 硬解(无设备), 探测不到尺寸 → mp4 "dimensions not set" 失败;
    # 而 -c copy 输出 .ts 不经过 mp4 muxer, 稳定可靠 (真机实测 OK)。
    ffmpeg_exe = find_ffmpeg() or "ffmpeg"
    if temp_dir:
        ensure_dir(temp_dir)
        part_path = os.path.join(temp_dir, os.path.basename(output_path) + '.part')
    else:
        part_path = output_path
    # 临时文件名以 .part 结尾, ffmpeg 无法靠后缀猜封装格式 -> 必须显式 -f mpegts;
    # 否则报错 "Unable to find a suitable output format"。
    fmt_args = ['-f', 'mpegts'] if output_path.lower().endswith('.ts') else []
    # -hide_banner + -loglevel warning: OpenWrt ffmpeg 的版本横幅有 4000+ 字节(7行 configuration,
    # 每行 700 字符), 会把真正的错误挤出日志尾部, 前端只看到 "static --enable-pthreads..." 一头雾水。
    # 掐掉横幅只留 warning/error, 下载失败时错误信息一目了然。
    cmd = [
        ffmpeg_exe, "-y",
        "-hide_banner", "-loglevel", "warning",
        "-allowed_extensions", "ALL",
        "-protocol_whitelist", "file,http,https,tcp,tls,crypto",
        "-analyzeduration", "10000000", "-probesize", "10000000",
        "-threads", config.get('ffmpeg_threads', '2'),
        "-user_agent", "Mozilla/5.0",
        "-headers", headers,
        "-i", m3u8_url,
        "-c", "copy",
        "-progress", "pipe:1", "-nostats",
    ] + fmt_args + [part_path]
    
    log_file = open(os.path.join(LOG_DIR, f"{task_id}.log"), 'w')
    start_time = time.time()
    last_bytes = 0
    last_time = start_time
    
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=log_file,
                                bufsize=1, universal_newlines=True)
        with TASK_PROCS_LOCK:
            TASK_PROCS[task_id] = proc   # 记录 PID, 供 cancel_task 真正终止

        # 独立进度监视线程: 每秒 stat 真实文件大小算速度。
        # 这个 OpenWrt ffmpeg 的 -progress 只在结束时输出一个块, 启动探测阶段(卡 v4l2m2m)
        # 长达几十秒无任何输出 -> 只靠 -progress 前端速度条会一直 0。
        # 直接 stat 输出文件最可靠, 不依赖 ffmpeg 的输出格式。
        stat_stop = threading.Event()
        def _watch_size():
            last_sz = 0
            last_t = time.time()
            while not stat_stop.wait(1):
                try:
                    cur_sz = os.path.getsize(part_path) if os.path.exists(part_path) else 0
                except OSError:
                    cur_sz = last_sz
                now = time.time()
                dt = now - last_t
                if dt >= 0.5:
                    spd = (cur_sz - last_sz) / dt
                    last_sz, last_t = cur_sz, now
                    update_task(task_id, file_size=cur_sz,
                               speed=format_speed(max(0, spd)),
                               last_update=time.strftime('%H:%M:%S'))
        threading.Thread(target=_watch_size, daemon=True).start()

        # 累积一个 progress 块 (ffmpeg 每 N 秒输出一批 key=value)
        block = {}
        
        for raw_line in proc.stdout:
            line = raw_line.strip()
            if '=' not in line:
                continue
            k, _, v = line.partition('=')
            k = k.strip()
            # ffmpeg -progress 输出的是 total_size(字节), 不是 size
            if k == 'total_size':
                k = 'size'
            block[k] = v.strip()
            # 关键: ffmpeg 每个 progress 块以 progress=continue/end 结束, 块之间没有空行!
            # 旧代码按空行切块 -> 整个分支从不执行, size/speed 永远 0。
            if k == 'progress':
                if block:
                    # 解析这个块
                    if 'out_time_ms' in block:
                        out_time_ms = int(block['out_time_ms']) / 1000000  # 秒
                        # 估算总时长 假设视频约 1200 秒 (20分钟), 可从 log 里读但太麻烦
                        # 用 out_time / total_seconds * 100
                        estimated_total = 1200  # 默认 20 分钟
                        progress = round(min(out_time_ms / estimated_total * 100, 99.9), 1)
                        # 关键: 把算出的进度写回 block, 否则下游 block.get('_progress',0) 永远 0
                        block['_progress'] = progress
                    if 'size' in block:
                        try:
                            cur_size = int(block['size'])
                            now = time.time()
                            dt = now - last_time
                            if dt >= 0.5:
                                dbytes = cur_size - last_bytes
                                speed_bps = dbytes / dt if dt > 0 else 0
                                last_bytes = cur_size
                                last_time = now
                                update_task(task_id,
                                           speed=format_speed(speed_bps),
                                           file_size=cur_size)
                        except (ValueError, KeyError):
                            pass
                    if 'progress' in block and block['progress'] == 'end':
                        update_task(task_id, status='merging',
                                   last_update=time.strftime('%H:%M:%S'))
                    else:
                        # 下载中
                        if 'size' in block:
                            update_task(task_id,
                                       status='downloading',
                                       progress=block.get('_progress', 0),
                                       last_update=time.strftime('%H:%M:%S'))
                block = {}
                continue
            
            # 收集逻辑已移到循环开头: 按 progress= 行结束时立即处理该块
        
        # 最后一个块
        if block:
            if 'progress' in block and block['progress'] == 'end':
                update_task(task_id, status='merging')
        
        proc.wait()
        stat_stop.set()   # 停掉大小监视线程, 后面的最终状态由主流程写
        log_file.close()
        with TASK_PROCS_LOCK:
            TASK_PROCS.pop(task_id, None)   # 进程已结束, 注销

        # 用户已取消: 不覆盖成 completed/failed, 清掉半成品退出
        if is_cancelled(task_id):
            try:
                if os.path.exists(part_path):
                    os.remove(part_path)
            except Exception:
                pass
            cleanup_temp_dir(temp_dir)
            print(f"[FFmpeg 🛑] 已取消: {task_id}")
            return

        elapsed = time.time() - start_time
        
        if proc.returncode == 0 and os.path.exists(part_path):
            size = os.path.getsize(part_path)
            if size > 10 * 1024:
                # 同盘原子移动: 剧名目录里只会看到最终 TS, 不会有 .part 半成品
                ensure_dir(os.path.dirname(output_path))
                if part_path != output_path:
                    os.replace(part_path, output_path)
                cleanup_temp_dir(temp_dir)
                avg_speed = size / elapsed if elapsed > 0 else 0
                update_task(task_id, status='completed', progress=100,
                           file_size=size, last_update=time.strftime('%H:%M:%S'),
                           speed=format_speed(avg_speed))
                print(f"[FFmpeg ✅] {output_path} ({format_size(size)}, 用时{elapsed:.0f}s, 平均{format_speed(avg_speed)})")
            else:
                if os.path.exists(part_path):
                    os.remove(part_path)
                cleanup_temp_dir(temp_dir)
                update_task(task_id, status='failed', error='输出文件过小')
        else:
            cleanup_temp_dir(temp_dir)
            log_content = ""
            try:
                with open(os.path.join(LOG_DIR, f"{task_id}.log")) as f:
                    log_content = f.read()
                # 过滤 ffmpeg 版本横幅(configuration/built/library mismatch 等), 只留真正的错误行
                _noise = ('ffmpeg version', 'built with', 'configuration:', 'WARNING: library',
                          '  avutil', '  avcodec', '  avformat', '  avdevice', '  avfilter',
                          '  avutil', 'libav', '  libsw')
                _lines = [ln for ln in log_content.splitlines()
                          if ln.strip() and not any(ln.lstrip().startswith(n) for n in _noise)]
                log_content = '\n'.join(_lines)[-1200:]
            except Exception:
                pass
            update_task(task_id, status='failed',
                       error=f"FFmpeg exit={proc.returncode}\n{log_content or '（无错误详情，请查看任务日志）'}")
    except Exception as e:
        log_file.close()
        cleanup_temp_dir(temp_dir)
        update_task(task_id, status='failed', error=str(e))

# ============ Python 纯代码 HLS 下载 (无需 ffmpeg) ============
def parse_m3u8_playlist(m3u8_url, content):
    """解析 m3u8 播放列表，返回 ts 分片列表和加密信息"""
    base_url = m3u8_url.rsplit('/', 1)[0] + '/'
    segments = []
    has_encryption = False
    key_url = None
    
    for line in content.split('\n'):
        line = line.strip()
        if not line:
            continue
        if line.startswith('#EXT-X-KEY'):
            has_encryption = True
            # 提取 URI
            m = re.search(r'URI="([^"]+)"', line)
            if m:
                key_uri = m.group(1)
                key_url = urljoin(base_url, key_uri) if not key_uri.startswith('http') else key_uri
        elif line.startswith('#'):
            continue
        else:
            # 分片 URL
            if line.startswith('http'):
                segments.append(line)
            else:
                segments.append(urljoin(base_url, line))
    
    return segments, has_encryption, key_url

def download_hls_python(m3u8_url, output_path, task_id, temp_dir=None):
    """
    Python 纯代码下载 HLS (无需 ffmpeg):
    1. 下载 m3u8 播放列表
    2. 每个分片单独下载到本集临时目录 (.vdparts-<taskid>/seg_00001.ts ...)
    3. 按原顺序合并为最终 TS, 然后删除临时目录
    ⚠️ 如果有加密(key)，会跳过并提示安装 ffmpeg
    """
    print(f"[Python 🐍] 下载 HLS: {m3u8_url[:80]}")
    update_task(task_id, status='downloading', last_update=time.strftime('%H:%M:%S'))

    safe_path = output_path
    if safe_path.endswith('.mp4'):
        safe_path = safe_path[:-4] + '.ts'
    if not temp_dir:
        # 没指定时同样用 pick_dl_temp_dir: 下载盘/.vdcache, 超上限则放剧集目录
        temp_dir, _ = pick_dl_temp_dir(task_id, os.path.dirname(safe_path))

    # 1. 下载 m3u8
    m3u8_content = http_get(m3u8_url, timeout=30)
    if not m3u8_content:
        cleanup_temp_dir(temp_dir)
        update_task(task_id, status='failed', error='无法下载 m3u8 文件')
        return

    # 2. 解析
    segments, has_encryption, key_url = parse_m3u8_playlist(m3u8_url, m3u8_content)

    if has_encryption:
        msg = "此视频有 HLS 加密 (AES-128)，Python 无法解密。请安装 ffmpeg：opkg install ffmpeg"
        print(f"[Python ❌] {msg}")
        cleanup_temp_dir(temp_dir)
        update_task(task_id, status='failed', error=msg)
        return

    if not segments:
        cleanup_temp_dir(temp_dir)
        update_task(task_id, status='failed', error='m3u8 里没有分片')
        return

    ensure_dir(temp_dir)
    print(f"[Python 📋] 共 {len(segments)} 个分片, 临时目录: {temp_dir}")

    total = len(segments)
    downloaded = 0
    total_bytes = 0
    last_bytes = 0
    last_time = time.time()

    try:
        # 3. 分片逐个落盘到每集临时目录
        # 临时目录由 pick_dl_temp_dir 选定: 下载盘/.vdcache 或剧集目录, 都在硬盘上, 合并完成后必删。
        for i, seg_url in enumerate(segments):
            if is_cancelled(task_id):   # 用户取消 → 停下载
                cleanup_temp_dir(temp_dir)
                print(f"[Python HLS 🛑] 已取消: {task_id}")
                return
            seg_path = os.path.join(temp_dir, 'seg_%05d.ts' % i)
            ok, err = download_binary_to_file(seg_url, seg_path, timeout=30)
            if not ok:
                print(f"[Python ⚠️] 分片 {i} 下载失败: {err}")
                continue
            downloaded += 1
            total_bytes += os.path.getsize(seg_path)

            progress = round((downloaded / total) * 100, 1)
            now = time.time()
            dt = now - last_time
            if dt >= 0.5:
                speed_now = (total_bytes - last_bytes) / dt
                last_bytes, last_time = total_bytes, now
                update_task(task_id, status='downloading', progress=progress,
                           file_size=total_bytes, speed=format_speed(speed_now),
                           last_update=time.strftime('%H:%M:%S'))
            else:
                update_task(task_id, status='downloading', progress=progress,
                           file_size=total_bytes,
                           last_update=time.strftime('%H:%M:%S'))

        if downloaded > 0:
            # 4. 按播放列表原顺序合并; 缺片跳过, 不插入空文件破坏时间戳
            update_task(task_id, status='merging',
                        last_update=time.strftime('%H:%M:%S'))
            ensure_dir(os.path.dirname(safe_path))
            with open(safe_path, 'wb') as out:
                for i in range(total):
                    seg_path = os.path.join(temp_dir, 'seg_%05d.ts' % i)
                    if not os.path.exists(seg_path):
                        continue
                    with open(seg_path, 'rb') as f:
                        shutil.copyfileobj(f, out, 1024 * 1024)
            size = os.path.getsize(safe_path)
            cleanup_temp_dir(temp_dir)
            update_task(task_id, status='completed', progress=100,
                       file_size=size, output_path=safe_path,
                       last_update=time.strftime('%H:%M:%S'))
            print(f"[Python ✅] 合成完成: {safe_path} ({format_size(size)}, {downloaded}/{total} 分片)")
            if safe_path != output_path:
                update_task(task_id, output_path=safe_path)
        else:
            cleanup_temp_dir(temp_dir)
            update_task(task_id, status='failed', error='所有分片下载失败')

    except Exception as e:
        try:
            if os.path.exists(safe_path):
                os.remove(safe_path)
        except Exception:
            pass
        cleanup_temp_dir(temp_dir)
        update_task(task_id, status='failed', error=str(e))
        print(f"[Python ❌] 异常: {e}")

def download_file_python(url, output_path, task_id, temp_dir=None):
    """Python 下载直链文件 (mp4/mkv 等)。直链不是 HLS 分片, 只能整文件流式下载。"""
    print(f"[Python 🐍] 下载直链: {url[:80]}")

    if temp_dir:
        ensure_dir(temp_dir)
        part_path = os.path.join(temp_dir, os.path.basename(output_path) + '.part')
    else:
        part_path = output_path

    try:
        req = urllib.request.Request(_ascii_url(url), headers={
            'User-Agent': 'Mozilla/5.0',
            'Accept': '*/*',
        })

        downloaded = 0
        last_bytes = 0
        last_time = time.time()
        update_task(task_id, status='downloading', progress=0)

        with urllib.request.urlopen(req, timeout=30) as resp:
            total = int(resp.headers.get('Content-Length', 0))
            ensure_dir(os.path.dirname(part_path))

            with open(part_path, 'wb') as f:
                while True:
                    if is_cancelled(task_id):   # 用户取消 → 停下载
                        f.close()
                        try:
                            os.remove(part_path)
                        except Exception:
                            pass
                        cleanup_temp_dir(temp_dir)
                        print(f"[Python 🛑] 已取消: {task_id}")
                        return
                    chunk = resp.read(65536)  # 64KB
                    if not chunk:
                        break
                    f.write(chunk)
                    downloaded += len(chunk)
                    progress = round(downloaded / total * 100, 1) if total > 0 else 0
                    now = time.time()
                    dt = now - last_time
                    if dt >= 0.5:
                        speed_now = (downloaded - last_bytes) / dt
                        last_bytes, last_time = downloaded, now
                        update_task(task_id, progress=progress, file_size=downloaded,
                                   speed=format_speed(speed_now))
                    else:
                        update_task(task_id, progress=progress, file_size=downloaded)

        size = os.path.getsize(part_path)
        if size > 0:
            ensure_dir(os.path.dirname(output_path))
            if part_path != output_path:
                os.replace(part_path, output_path)
            cleanup_temp_dir(temp_dir)
            update_task(task_id, status='completed', progress=100, file_size=size)
            print(f"[Python ✅] 下载完成: {output_path} ({format_size(size)})")
        else:
            if os.path.exists(part_path):
                os.remove(part_path)
            cleanup_temp_dir(temp_dir)
            update_task(task_id, status='failed', error='文件为空')

    except Exception as e:
        cleanup_temp_dir(temp_dir)
        update_task(task_id, status='failed', error=str(e))
        print(f"[Python ❌] 下载失败: {e}")

# ============= 下载任务管理 =============
def start_download(url, name, download_dir=None, engine='auto', folder=None, resolve_share=True):
    """
    启动下载任务
    引擎选择:
      - auto: m3u8走ffmpeg(有)/Python(无)；直链走Python
      - ffmpeg: 强制ffmpeg
      - python: 强制Python
    folder: 剧名归类目录, 传入后在 download_dir 下自动建一级子文件夹, 避免文件全部平铺太乱
    resolve_share: 是否解析分享页HTML(耗时的HTTP请求)。批量下载传 False——
                   剧集URL来自详情接口已是m3u8直链, 无需逐个解析, 否则N集串行阻塞N×12秒,
                   前端await超时表现为"点了没反应"。
    """
    if not url:
        return None, "URL必填"
    
    if not download_dir:
        download_dir = config.get('download_path', DEFAULT_DOWNLOAD_PATH)
    ensure_dir(download_dir)

    # 按搜索剧名自动建一级子目录: /mnt/sdc1/downloads/西游记/第01集.ts
    # folder 为空(老客户端/直链无名称)时保持平铺, 兼容旧行为
    target_dir = download_dir
    safe_folder = safe_filename(folder) if folder else ''
    if safe_folder:
        target_dir = os.path.join(download_dir, safe_folder)
        ensure_dir(target_dir)

    task_id = _gen_id()
    safe_nm = safe_filename(name or url.split('/')[-1][:40])
    
    # 先拆畸形播放串(线路分组符 $$$ / 正片$ 等) → 再按需解析分享页 HTML 提取真实 m3u8。
    # 顺序不能反: 否则带 $$$ 的串会因含 .m3u8 被当成直链, ffmpeg 报 Invalid data。
    url = extract_real_video_url(url)
    if resolve_share:
        url = resolve_share_page_m3u8(url)
    is_m3u8 = is_m3u8_url(url)

    # 决定用什么引擎 —— engine 参数现在真正生效:
    #   auto   : m3u8→ffmpeg, 直链→python
    #   ffmpeg : 强制 ffmpeg (m3u8 解密封装 MP4)
    #   python : 强制 python (m3u8 走分片合并成 ts, 加密的会提示装 ffmpeg)
    if engine == 'ffmpeg':
        if not check_ffmpeg():
            return None, "❌ 你选择了 FFmpeg 引擎但未安装！\n请执行: opkg update && opkg install ffmpeg"
        engine_used = 'ffmpeg'
    elif engine == 'python':
        engine_used = 'python'
    else:  # auto
        if is_m3u8:
            if not check_ffmpeg():
                return None, "❌ FFmpeg 未安装！m3u8/HLS 需要它解密合并\n请执行: opkg update && opkg install ffmpeg\n(也可以在引擎里选 Python，但未加密才会成功)"
            engine_used = 'ffmpeg'
        else:
            engine_used = 'python'

    # 输出文件名
    if is_m3u8 and engine_used == 'ffmpeg':
        output_ext = ".ts"   # OpenWrt ffmpeg 封装 mp4 常因无硬解设备失败, TS 稳定(见 download_with_ffmpeg)
    elif is_m3u8 and engine_used == 'python':
        output_ext = ".ts"
    else:
        parsed = urlparse(url)
        ext = os.path.splitext(parsed.path)[1]
        output_ext = ext if ext and len(ext) < 5 else ".mp4"
    output_name = safe_nm + output_ext
    
    output_path = os.path.join(target_dir, output_name)
    
    # 避免重名
    counter = 1
    while os.path.exists(output_path):
        base = safe_nm + "_" + str(counter)
        output_path = os.path.join(target_dir, base + output_ext)
        counter += 1

    # 每集专属临时目录: 跟随下载目录放下载盘/.vdcache, 缓存超上限则放剧集目录。
    # 合并完成后必删, 用户只看到干净的剧名/集名.ts; 不进 /usr/videodownload, 也不占 /tmp 运行内存。
    temp_dir, _in_cache = pick_dl_temp_dir(task_id, target_dir)
    
    task = {
        'id': task_id, 'name': safe_nm, 'url': url,
        'engine': engine_used, 'output_path': output_path,
        'is_m3u8': is_m3u8,
        'status': 'pending', 'progress': 0, 'speed': '0 B/s',
        'file_size': 0, 'download_seconds': 0,
        'added_time': time.strftime('%Y-%m-%d %H:%M:%S'),
        'last_update': time.strftime('%Y-%m-%d %H:%M:%S'),
        'error': '',
    }
    
    # 批量建 67 个任务时每个都要 insert, 必须原子化(锁内 load+insert+save),
    # 否则和已启动的下载线程 update_task 互相覆盖
    with TASKS_LOCK:
        tasks = load_tasks()
        tasks.insert(0, task)
        save_tasks(tasks)

    # 启动下载线程 —— 先申请并发槽位, 拿到才开始下载, 拿不到排队(queued)
    def run():
        if not _acquire_dl_slot(task_id):
            cleanup_temp_dir(temp_dir)   # 排队期间被取消, 别留空文件夹
            return
        try:
            update_task(task_id, status='downloading',
                        last_update=time.strftime('%H:%M:%S'))
            if engine_used == 'ffmpeg':
                download_with_ffmpeg(url, output_path, task_id, temp_dir=temp_dir)
            elif is_m3u8:
                download_hls_python(url, output_path, task_id, temp_dir=temp_dir)
            else:
                download_file_python(url, output_path, task_id, temp_dir=temp_dir)
        finally:
            _release_dl_slot()   # 无论完成/失败/取消都释放槽位, 让排队任务补上
    
    threading.Thread(target=run, daemon=True).start()
    
    return task, None

def cancel_task(task_id):
    task = get_task_by_id(task_id)
    if not task:
        return False
    # 先标记取消 (python 下载循环会轮询该状态自行停止)
    update_task(task_id, status='cancelled',
                last_update=time.strftime('%H:%M:%S'))
    # 唤醒排队中的任务线程: 让它立刻发现自己被取消并退出队列
    _notify_dl_config_changed()
    # 真正终止 ffmpeg 子进程 (不只是改状态)
    killed = False
    with TASK_PROCS_LOCK:
        proc = TASK_PROCS.get(task_id)
    if proc and proc.poll() is None:
        try:
            proc.terminate()          # 先 SIGTERM
            try:
                proc.wait(timeout=3)
            except Exception:
                proc.kill()           # 3 秒不退则 SIGKILL
            killed = True
        except Exception:
            pass
    with TASK_PROCS_LOCK:
        TASK_PROCS.pop(task_id, None)
    print(f"[🛑 取消] {task_id} " + ("ffmpeg进程已终止" if killed else "python下载将自行停止"))
    return True

def get_task_by_id(task_id):
    for t in load_tasks():
        if t['id'] == task_id:
            return t
    return None

# ============= HTTP API =============
class Handler(BaseHTTPRequestHandler):
    
    def send_json(self, data):
        body = json.dumps(data, ensure_ascii=False, indent=2).encode('utf-8')
        self.send_response(200)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    
    def serve_image(self, query):
        """封面代理: /api/image?url=<外链图片>, 输出二进制图片。
        浏览器只访问 LuCI 同源地址, 由路由器抓取外链, 绕开浏览器侧 DNS/证书失败。"""
        params = parse_qs(query)
        url = params.get('url', [''])[0]
        # force=1: 只重抓这一张, 跳过它自己的缓存; 普通加载不带 force 走缓存
        force = str(params.get('force', [''])[0]).lower() in ('1', 'true', 'yes')
        data, mime, err = fetch_image_bytes(url, force=force)
        if data is None:
            body = json.dumps({'error': err or '封面获取失败'}, ensure_ascii=False).encode('utf-8')
            self.send_response(404)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(200)
        self.send_header('Content-Type', mime or 'image/jpeg')
        self.send_header('Cache-Control', 'public, max-age=604800')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        parsed = urlparse(self.path)
        # 图片是二进制流, 不能走 send_json
        if parsed.path == '/api/image':
            try:
                self.serve_image(parsed.query)
            except Exception as e:
                body = json.dumps({'error': str(e)}).encode('utf-8')
                self.send_response(500)
                self.send_header('Content-Type', 'application/json; charset=utf-8')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            return
        try:
            params = parse_qs(parsed.query)
            resp = self.handle_get(parsed.path, params)
        except Exception as e:
            resp = {"error": str(e)}
        self.send_json(resp)
    
    def do_POST(self):
        cl = int(self.headers.get('Content-Length', 0))
        body = self.rfile.read(cl).decode('utf-8')
        try:
            data = json.loads(body) if body else {}
        except json.JSONDecodeError:
            data = {}
        try:
            resp = self.handle_post(self.path.split('?')[0], data)
        except Exception as e:
            resp = {"error": str(e)}
        self.send_json(resp)
    
    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type')
        self.end_headers()
    
    # ---------- GET ----------
    def handle_get(self, path, params):
        # === 源管理 ===
        if path == '/api/sources':
            return {"sources": load_sources(), "max": MAX_SOURCES}

        elif path == '/api/adult-enabled':
            # 前端初始化勾选框: 以成人源实际启用状态为准, 不再只信 localStorage
            return get_adult_state()
        
        elif path == '/api/sources/test':
            src_id = params.get('id', [''])[0]
            src = next((s for s in load_sources() if s['id'] == src_id), None)
            if src:
                ok, msg = test_source(src)
                return {"success": ok, "message": msg}
            return {"success": False, "message": "源不存在"}
        
        # === 搜索 ===
        elif path == '/api/search':
            kw = params.get('keyword', [''])[0]
            src_ids = params.get('sources', [''])[0]
            if not kw:
                return {"error": "keyword required", "results": []}
            sid_list = [s for s in src_ids.split(',') if s] if src_ids else None
            # 成人开关只跟随本次搜索请求, 默认不勾选; 不写 UCI 配置文件
            adult = params.get('include_adult', [''])[0]
            include_adult = str(adult).lower() in ('1', 'true', 'yes', 'on')
            # 匹配精度: 搜索页下拉条传入 ratio(0/0.5/.../1.0); 不传用默认0.8
            ratio_raw = params.get('ratio', [''])[0]
            match_ratio = _parse_ratio(ratio_raw) if ratio_raw != '' else None
            results = search_video(kw, sid_list, include_adult=include_adult, match_ratio=match_ratio)
            return {"keyword": kw, "results": results, "count": len(results),
                    "diagnostics": LAST_SEARCH_DIAG}
        
        # === 详情 ===
        elif path == '/api/detail':
            vid = params.get('id', [''])[0]
            sid = params.get('source', [''])[0]
            if not vid:
                return {"error": "id required"}
            src = next((s for s in load_sources() if s['id'] == sid), None)
            if not src:
                return {"error": "source not found"}
            detail = get_detail(src, vid)
            if detail:
                lines = get_episode_lines(detail)
                # line 参数: 前端切换线路时传索引; 不传则默认集数最多的线路
                line_param = params.get('line', [''])[0]
                try:
                    line_index = int(line_param) if str(line_param).strip() else None
                except (ValueError, TypeError):
                    line_index = None
                episodes = parse_episodes(detail, src['name'], line_index=line_index)
                return {"detail": detail, "episodes": episodes, "lines": lines,
                        "current_line": episodes[0]['line'] if episodes else 0,
                        "source_name": src['name']}
            return {"error": "Not found"}
        
        # === 任务 ===
        elif path == '/api/tasks':
            tasks = load_tasks()
            save_tasks(tasks)
            running = [t for t in tasks if t['status'] in ('downloading','pending','queued','paused','merging')]
            done = [t for t in tasks if t['status'] == 'completed']
            failed = [t for t in tasks if t['status'] in ('failed','cancelled')]
            return {"tasks": tasks, "running": len(running), "completed": len(done), "failed": len(failed)}
        
        elif path == '/api/log':
            tid = params.get('id', [''])[0]
            lp = os.path.join(LOG_DIR, f"{tid}.log")
            if os.path.exists(lp):
                with open(lp, 'r') as f:
                    return {"log": f.read()[-3000:]}
            return {"log": ""}
        
        elif path == '/api/logs':
            """全局实时日志 - Tail 风格"""
            # 参数: task_id (可选, 空=全局最新)
            tid = params.get('task_id', [''])[0]
            n = int(params.get('n', ['100'])[0])  # 行数
            all_lines = []
            
            if tid:
                # 指定任务的日志
                lp = os.path.join(LOG_DIR, f"{tid}.log")
                if os.path.exists(lp):
                    with open(lp, 'r') as f:
                        for line in f.readlines()[-n:]:
                            all_lines.append({"t": "", "task": tid, "line": line.rstrip()})
            else:
                # 全局: 读所有 log 文件的最新内容 + 任务状态
                tasks = load_tasks()
                
                # 1. 每个任务的状态行
                for t in tasks[:50]:
                    all_lines.append({
                        "t": t.get('last_update', ''),
                        "task": t['id'],
                        "name": t['name'],
                        "status": t['status'],
                        "progress": t.get('progress', 0),
                        "speed": t.get('speed', ''),
                        "size": format_size(t.get('file_size', 0)),
                        "line": f"[{t['status'].upper():12}] {t['name']} - {t.get('progress',0)}% - {t.get('speed','0 B/s')} - {format_size(t.get('file_size',0))}"
                    })
                
                # 2. 每个运行中任务的日志 tail
                for t in tasks:
                    if t['status'] in ('downloading', 'merging', 'pending'):
                        lp = os.path.join(LOG_DIR, f"{t['id']}.log")
                        if os.path.exists(lp):
                            try:
                                with open(lp, 'r') as f:
                                    lines = f.readlines()[-5:]
                                for line in lines:
                                    all_lines.append({
                                        "t": "", "task": t['id'], "name": t['name'],
                                        "line": line.rstrip()[:200]
                                    })
                            except Exception:
                                pass
            
            return {"logs": all_lines, "count": len(all_lines)}
        
        elif path == '/api/config':
            read_config()
            # CPU 核心数放在顶层, 不写进 config 字典(避免 save_config 把它存进 UCI)
            try:
                _cpu = os.cpu_count() or 2
            except Exception:
                _cpu = 2
            try:
                _tmp = get_dl_cache_info()
            except Exception:
                _tmp = {"current_mb": 0, "limit_mb": DEFAULT_DL_CACHE_MB}
            return {"config": config, "cpu_count": _cpu, "dl_cache": _tmp}
        
        elif path == '/api/system':
            _ff = find_ffmpeg()
            _ff_ok = bool(_ff and check_ffmpeg())
            if _ff_ok:
                _ff_hint = _ff
            elif _ff:
                _ff_hint = "找到 %s 但无法执行, 请检查文件权限" % _ff
            else:
                _ff_hint = "未在 PATH / 常见路径 / opkg 记录 / U盘挂载点找到 ffmpeg"
            return {
                "ffmpeg_installed": _ff_ok,
                "ffmpeg_path": _ff or "",
                "ffmpeg_hint": _ff_hint,
                "python_ok": True,
                "download_path": config.get('download_path', DEFAULT_DOWNLOAD_PATH),
                "sources_count": len(load_sources()),
                "sources_enabled": len(get_enabled_sources()),
                "tasks_total": len(load_tasks()),
            }
        
        elif path == '/api/clear':
            tasks = load_tasks()
            kept = [t for t in tasks if t['status'] in ('downloading','pending','paused','merging')]
            save_tasks(kept)
            return {"cleared": len(tasks)-len(kept)}
        
        return {"error": "Not found: " + path}
    
    # ---------- POST ----------
    def handle_post(self, path, data):
        # === 源管理 ===
        if path == '/api/sources/add':
            name = data.get('name', '').strip()
            search_url = data.get('search_url', '').strip()
            detail_url = data.get('detail_url', '').strip()
            if not name or not search_url:
                return {"success": False, "error": "名称和搜索URL必填"}
            src, err = add_source(name, search_url, detail_url)
            if err:
                return {"success": False, "error": err}
            return {"success": True, "source": src}
        
        elif path == '/api/sources/update':
            sid = data.get('id', '')
            if not sid:
                return {"success": False}
            src = update_source(sid,
                name=data.get('name'),
                enabled=data.get('enabled'),
                search_url=data.get('search_url'),
                detail_url=data.get('detail_url'))
            return {"success": src is not None, "source": src}
        
        elif path == '/api/sources/delete':
            sid = data.get('id', '')
            delete_source(sid)
            return {"success": True}

        elif path == '/api/adult-enabled':
            # 🔞勾选框切换成人源总开关: enabled=true(绿,参与搜索) / false(红,不参与)
            enabled = data.get('enabled', False)
            return set_adult_enabled(enabled)
        
        elif path == '/api/sources/import':
            """从 TVBox 订阅链接批量导入源"""
            sub_url = data.get('url', '').strip()
            if not sub_url:
                return {"success": False, "error": "订阅URL必填"}
            
            result = import_subscription(sub_url)
            
            # 也支持直接传 JSON (前端粘贴原始JSON)
            if not result.get('success') and data.get('json_data'):
                try:
                    sub = json.loads(data['json_data'])
                    # 临时处理，直接复用 import_subscription 逻辑
                    # 简化：直接调用一个处理函数
                    from io import StringIO
                    import tempfile
                    tmp = tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False)
                    json.dump(sub, tmp)
                    tmp.close()
                    result = import_subscription('file://' + tmp.name)
                    os.unlink(tmp.name)
                except Exception as e:
                    result = {"success": False, "error": str(e)}
            
            return result
        
        elif path == '/api/sources/smart-add':
            """智能添加: 只贴一个地址, 自动判断订阅/单条API并推断接口"""
            return smart_add_source(data.get('url', ''), data.get('name'))

        elif path == '/api/sources/bulk-add':
            """批量手动添加"""
            sources_list = data.get('sources', [])
            added, skipped = add_sources_bulk(sources_list)
            return {"success": True, "added": len(added), "skipped": skipped}

        elif path == '/api/sources/upload-files':
            """批量上传多个配置文件(最多99个): 逐个解析, 汇总每个文件的结果"""
            files = data.get('files', [])
            if not isinstance(files, list) or not files:
                return {"success": False, "error": "没有收到文件"}
            if len(files) > MAX_UPLOAD_FILES:
                return {"success": False, "error": f"一次最多上传 {MAX_UPLOAD_FILES} 个文件"}
            results = []
            total_imported = 0
            global_prefix = data.get('name_prefix')
            for f in files:
                fname = str(f.get('name', '未命名'))[:60]
                content = f.get('content', '')
                # 前缀: 用户填了就用统一的; 留空则用该文件自己的文件名(去后缀)
                prefix = global_prefix
                if not prefix:
                    prefix = os.path.splitext(fname)[0]   # config.json -> config
                r = import_config_content(content, name_prefix=prefix)
                if r.get('success'):
                    n = r.get('imported', 0)
                    total_imported += n
                    results.append({"name": fname, "ok": True, "imported": n,
                                    "message": r.get('message', '')})
                else:
                    results.append({"name": fname, "ok": False, "imported": 0,
                                    "error": r.get('error', '解析失败')})
            return {"success": True, "imported": total_imported,
                    "file_count": len(files), "results": results,
                    "message": f"共处理 {len(files)} 个文件，新增 {total_imported} 个源"}

        elif path == '/api/sources/upload-file':
            """上传单个配置文件(任意后缀名)解析导入: 格式不对明确报错, 对则解析"""
            prefix = data.get('name_prefix')
            if not prefix and data.get('name'):
                prefix = os.path.splitext(str(data.get('name'))[:60])[0]
            return import_config_content(data.get('content', ''), name_prefix=prefix)
        
        # === 下载 ===
        elif path == '/api/download':
            url = data.get('url', '').strip()
            name = data.get('name', '').strip()
            engine = data.get('engine', 'auto')
            folder = str(data.get('folder', '') or '').strip()
            if not url:
                return {"success": False, "error": "URL必填"}
            try:
                url = urllib.parse.unquote(url)
            except Exception:
                pass
            task, err = start_download(url, name or 'unknown', engine=engine, folder=folder)
            if err:
                return {"success": False, "error": err}
            return {"success": True, "task": task}
        
        elif path == '/api/download-batch':
            episodes = data.get('episodes', [])
            if not episodes:
                return {"success": False, "error": "episodes required"}
            folder = str(data.get('folder', '') or '').strip()
            created = []
            errors = []
            for ep in episodes:
                # resolve_share=False: 剧集URL已是m3u8直链, 跳过耗时的分享页HTML请求,
                # 否则多集串行阻塞(每集最多12s)会让前端await超时, 表现为"点了没反应"。
                task, err = start_download(
                    ep.get('url', ''),
                    ep.get('name', 'unknown'),
                    folder=folder or str(ep.get('folder', '') or '').strip(),
                    resolve_share=False
                )
                if task:
                    created.append(task)
                elif err:
                    errors.append(str(err))
            return {"success": True, "count": len(created), "tasks": created,
                    "failed": len(episodes) - len(created), "errors": errors[:5]}
        
        # === 任务控制 ===
        elif path == '/api/cancel':
            return {"success": cancel_task(data.get('id', ''))}
        
        # === 封面缓存: 前端「刷新封面」按钮调用, 只清当前搜索结果的图 ===
        elif path == '/api/image/clear':
            urls = data.get('urls') or []
            if isinstance(urls, str):
                urls = [urls]
            if not isinstance(urls, list):
                urls = []
            removed, total = clear_pic_cache(urls if urls else None)
            return {"success": True, "removed": removed, "remaining": total}

        # === 配置 ===
        elif path == '/api/config':
            for k, v in data.items():
                config[k] = str(v)
            ok, err = save_config()
            if not ok:
                return {"success": False, "error": err}
            # 并发模式/数量改了立即生效: 唤醒排队任务按新 limit 抢槽位
            _notify_dl_config_changed()
            # 下载缓存上限立即生效 (存下载盘/.vdcache, 不占 RAM, 超限后新任务改存剧集目录)
            _tmp_ok, _tmp_msg = apply_dl_cache_limit()
            return {"success": True, "config": config,
                    "dl_cache_msg": _tmp_msg, "dl_cache_ok": _tmp_ok}
        
        return {"error": "Not found: " + path}
    
    def log_message(self, format, *args):
        print(f"[{time.strftime('%H:%M:%S')}] {args[0][:100]}")

class SafeHTTPServer(socketserver.ThreadingMixIn, HTTPServer):
    """多线程 HTTP 服务 + 覆盖 server_bind 绕开 idna.

    1) ThreadingMixIn: 每个请求独立线程。单线程 HTTPServer 下, 任意一个慢请求
       (批量导入/搜索卡住)会把整个后端堵死, 后续所有请求无响应 -> LuCI 代理
       curl 超时报"后端服务无响应", 重启也没用(下次导入又堵)。多线程根治。
       daemon_threads=True: 主进程退出时不等待残留请求线程。
    2) server_bind 跳过标准 HTTPServer 里的 socket.getfqdn() 调用:
       OpenWrt python3-light 把 encodings/idna 拆到 python3-codecs 包, 未装时
       getfqdn 抛 LookupError: unknown encoding: idna, HTTPServer 启动即崩。
       server_name 只用于 Server 头/日志, 直接用 host 不影响功能。
    """
    daemon_threads = True
    allow_reuse_address = True

    def server_bind(self):
        socketserver.TCPServer.server_bind(self)
        self.server_name = self.server_address[0] or 'localhost'
        self.server_port = self.server_address[1]


def run_server(host='127.0.0.1', port=8899):
    read_config()
    ensure_state_dir()
    cleanup_stale_dl_temp()        # 清掉上次崩溃残留的每集临时目录, 重启后无活跃下载
    host = _safe_bind_host(host)   # 兜底: 脏 host 直接回退 127.0.0.1, 杜绝 gaierror 崩溃循环
    
    print(f"\n{'='*55}")
    print(f"  🎬 OpenWrt Video Downloader v3.0")
    print(f"  🔌 API:    http://{host}:{port}")
    print(f"  📁 下载:   {config.get('download_path', DEFAULT_DOWNLOAD_PATH)}")
    print(f"  🔧 源:     {len(load_sources())} 个 ({len(get_enabled_sources())} 启用)")
    # 启动横幅: ffmpeg -version 可能输出为空/执行失败, 绝不能让它把后端启动弄崩
    _ff = find_ffmpeg()
    if _ff:
        try:
            _ff_lines = subprocess.run([_ff, '-version'], capture_output=True,
                                       timeout=8).stdout.decode(errors='ignore').strip().splitlines()
            _ff_ver = _ff_lines[0] if _ff_lines else ('已找到 %s（无版本输出）' % _ff)
        except Exception as _fe:
            _ff_ver = '已找到但无法执行: ' + str(_fe)[:60]
        print(f"  🎞️ FFmpeg: ✅ {_ff_ver}")
    else:
        print(f"  🎞️ FFmpeg: ❌ 未安装")
    print(f"{'='*55}\n")
    
    server = SafeHTTPServer((host, port), Handler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n🛑 Shutting down...")
        server.server_close()

if __name__ == '__main__':
    raw_port = str(sys.argv[1]) if len(sys.argv) > 1 else '8899'
    raw_host = str(sys.argv[2]) if len(sys.argv) > 2 else '127.0.0.1'
    # 历史坏配置: argv 可能是 "'8899'" / "'127.0.0.1'", 先剥引号再转 int
    port = int(_clean_uci_value(raw_port))
    host = _clean_uci_value(raw_host)
    run_server(host, port)

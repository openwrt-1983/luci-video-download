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
import uuid
import re
import glob
import shutil
import subprocess
import threading
import socketserver
import urllib.request
import urllib.parse
import urllib.error
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs, urljoin

# ============= 路径 =============
STATE_DIR = "/tmp/videodownload"
TASK_FILE = os.path.join(STATE_DIR, "tasks.json")
LOG_DIR = os.path.join(STATE_DIR, "logs")
SOURCES_FILE = "/etc/config/videodownload_sources.json"
DEFAULT_DOWNLOAD_PATH = "/mnt/sdb1/downloads"
MAX_UPLOAD_FILES = 99      # 一次最多上传 99 个配置文件 (阿龙明确要求: 99 是文件个数)
MAX_SOURCES = 9999         # 源总数上限放宽 (不再卡 99, 否则多文件导入无意义)

# ============= 全局 =============
config = {}
TASK_PROCS = {}          # task_id ->subprocess.Popen, 用于真正取消 ffmpeg 进程
TASK_PROCS_LOCK = threading.Lock()

def is_cancelled(task_id):
    """任务是否已被用户取消 (python 下载循环里轮询用)"""
    t = get_task_by_id(task_id)
    return (not t) or t.get('status') == 'cancelled'

# ============= 目录 & 存储 =============
def ensure_state_dir():
    os.makedirs(STATE_DIR, exist_ok=True)
    os.makedirs(LOG_DIR, exist_ok=True)

def load_tasks():
    ensure_state_dir()
    if os.path.exists(TASK_FILE):
        try:
            with open(TASK_FILE, 'r') as f:
                return json.load(f)
        except Exception:
            pass
    return []

def save_tasks(tasks):
    ensure_state_dir()
    with open(TASK_FILE, 'w') as f:
        json.dump(tasks, f, ensure_ascii=False, indent=2)

def update_task(task_id, **kwargs):
    tasks = load_tasks()
    for t in tasks:
        if t['id'] == task_id:
            t.update(kwargs)
            save_tasks(tasks)
            return t
    return None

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

# 内置默认源
DEFAULT_SOURCES = [
    {
        "id": "src_sojson",
        "name": "SoJson 综合源",
        "enabled": True,
        "search_url": "https://api.vod.sojson.com/api/vod/?ac=list&wd={keyword}",
        "detail_url": "https://api.vod.sojson.com/api/vod/?ac=detail&ids={id}",
        "timeout": 8,
    },
    {
        "id": "src_aikan",
        "name": "AiKanVOD",
        "enabled": True,
        "search_url": "https://api.aikanvod.com/api.php/provide/vod/?ac=list&wd={keyword}",
        "detail_url": "https://api.aikanvod.com/api.php/provide/vod/?ac=detail&ids={id}",
        "timeout": 8,
    },
    {
        "id": "src_yso",
        "name": "YSou影视源",
        "enabled": False,
        "search_url": "https://api.ysou.co/api.php/provide/vod/?ac=list&wd={keyword}",
        "detail_url": "https://api.ysou.co/api.php/provide/vod/?ac=detail&ids={id}",
        "timeout": 8,
    },
]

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
    
    src_id = f"src_{str(uuid.uuid4())[:8]}"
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
    """测试源是否可用"""
    url = src['search_url'].replace('{keyword}', urllib.parse.quote('测试'))
    data = http_get(url, timeout=src.get('timeout', 10))
    if data:
        try:
            j = json.loads(data)
            if 'list' in j or 'vod' in j:
                return True, "可用"
        except Exception:
            pass
    return False, "无响应或格式错误"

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
        search_url = api
        detail_url = api
        
        # 推断 ac=list 格式
        if 'ac=' in api:
            # 已有 ac 参数
            search_url = api.replace('ac=detail', 'ac=list') if 'ac=detail' in api else api
            detail_url = api.replace('ac=list', 'ac=detail') if 'ac=list' in api else api
        elif 'wd=' in api or 'keyword' in api.lower():
            # 已经带搜索参数
            search_url = api.replace('{keyword}', urllib.parse.quote('{keyword}'))
            detail_url = api.replace('{keyword}', '').replace('wd=', 'ids=').replace('keyword=', 'ids=')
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
        
        src_id = f"src_{str(uuid.uuid4())[:8]}"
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
        
        src_id = f"src_{str(uuid.uuid4())[:8]}"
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
        if 'ac=' in api:
            su = api.replace('ac=detail', 'ac=list') if 'ac=detail' in api else api
            du = api.replace('ac=list', 'ac=detail') if 'ac=list' in api else api
        elif 'wd=' in api or 'keyword' in api.lower() or '{keyword}' in api:
            su = api
            du = api.replace('{keyword}', '').replace('wd=', 'ids=').replace('keyword=', 'ids=')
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
            "id": "src_" + str(uuid.uuid4())[:8],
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
                    if len(parts) >= 2:
                        config[parts[-1]] = val
    except Exception:
        pass
    
    config.setdefault('download_path', DEFAULT_DOWNLOAD_PATH)
    config.setdefault('api_port', '8899')
    config.setdefault('api_host', '127.0.0.1')
    config.setdefault('auto_start', '1')
    config.setdefault('ffmpeg_threads', '2')
    config.setdefault('max_concurrent_downloads', '2')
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
        # 清掉旧版本可能写入的 include_adult 残留(该开关只存在于当前搜索请求)
        subprocess.run(["uci", "delete", "videodownload.main.include_adult"],
                       capture_output=True, text=True, timeout=5)
        for key, val in config.items():
            if key == 'include_adult':
                continue
            r = subprocess.run(
                ["uci", "set", f"videodownload.main.{key}={val}"],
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

def http_get(url, timeout=12, headers=None):
    if headers is None:
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36',
            'Accept': 'application/json, text/plain, */*',
            'Referer': urlparse(_ascii_url(url)).scheme + '://' + urlparse(_ascii_url(url)).netloc + '/',
        }
    try:
        req = urllib.request.Request(_ascii_url(url), headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode('utf-8', errors='ignore')
    except Exception as e:
        print(f"  HTTP GET error {url[:60]}...: {e}")
        return None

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

def is_m3u8_url(url):
    if not url:
        return False
    ul = url.lower()
    return '.m3u8' in ul or 'hls' in ul

# ============= 多源并发搜索 =============
def search_from_source(src, keyword):
    """从单个源搜索"""
    url = src['search_url'].replace('{keyword}', urllib.parse.quote(keyword))
    timeout = src.get('timeout', 10)
    
    data = http_get(url, timeout=timeout)
    if not data:
        return []
    
    try:
        j = json.loads(data)
        # 兼容多种格式
        vod_list = j.get('list') or j.get('vod') or j.get('data', {}).get('list') or []
    except Exception:
        return []
    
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
            'pic': item.get('vod_pic', ''),
            'source_id': src['id'],
            'source_name': src['name'],
            'score': item.get('vod_score', ''),
        })
    return results

def search_video(keyword, source_ids=None, include_adult=False):
    """
    多源并发搜索
    source_ids: 指定从哪些源搜索，None=所有启用的源
    include_adult: 仅本次搜索有效(True=连成人源一起搜); 默认False, 不读写配置文件
    """
    sources = get_enabled_sources()
    if source_ids:
        sources = [s for s in sources if s['id'] in source_ids]

    # 成人内容过滤: 只按这次请求传来的开关决定, 不读 UCI (开关不持久化)
    if not include_adult:
        sources = [s for s in sources if not s.get('is_adult')]

    if not sources:
        return []
    
    print(f"\n🔍 搜索: {keyword} (从 {len(sources)} 个源)")
    
    all_results = []
    per_source = [[] for _ in sources]   # 每个源的结果独立存放, 避免写竞争

    # 并发搜索: 用标准库 threading, 不依赖 concurrent.futures
    # (OpenWrt python3-light 把 concurrent.futures 拆成独立包, 缺了会崩溃)
    threads = []
    def worker(idx, src):
        try:
            per_source[idx] = search_from_source(src, keyword)
            print(f"  ✅ {src['name']}: {len(per_source[idx])} 条")
        except Exception as e:
            print(f"  ❌ {src['name']}: {e}")

    # 最多 5 个线程并发
    max_workers = min(len(sources), 5)
    for start in range(0, len(sources), max_workers):
        batch = []
        for idx in range(start, min(start + max_workers, len(sources))):
            t = threading.Thread(target=worker, args=(idx, sources[idx]))
            t.start()
            batch.append(t)
        for t in batch:
            t.join()

    # 按源顺序汇总 + 去重 (同名 + 同类型算重复)
    seen = set()
    for results in per_source:
        for r in results:
            key = (r['name'], r['type'])
            if key not in seen:
                seen.add(key)
                all_results.append(r)

    print(f"📊 合计: {len(all_results)} 条 (去重后)")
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

def parse_episodes(detail, base_source):
    """解析详情中的剧集/播放列表"""
    episodes = []
    play_from = detail.get('vod_play_from', '')
    play_urls = detail.get('vod_play_url', '')
    
    if not play_urls:
        return episodes
    
    sources = play_urls.split('###')
    source_names = play_from.split('$$$') if play_from else ['默认']
    
    for i, src_url in enumerate(sources):
        src_name = source_names[i] if i < len(source_names) else f"源{i+1}"
        
        for item in src_url.split('#'):
            if '$' in item:
                ep_name, ep_url = item.split('$', 1)
                ep_url = ep_url.strip()
                if ep_url:
                    episodes.append({
                        'source': src_name,
                        'name': ep_name.strip(),
                        'url': ep_url,
                        'is_m3u8': is_m3u8_url(ep_url),
                        'base_source': base_source,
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

def download_with_ffmpeg(m3u8_url, output_path, task_id):
    """FFmpeg 全自动: 下载+解密+合成MP4 (ffmpeg已装时走这个)"""
    headers = (
        "User-Agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36\r\n"
    )
    
    ffmpeg_exe = find_ffmpeg() or "ffmpeg"
    cmd = [
        ffmpeg_exe, "-y",
        "-allowed_extensions", "ALL",
        "-protocol_whitelist", "file,http,https,tcp,tls,crypto",
        "-threads", config.get('ffmpeg_threads', '2'),
        "-user_agent", "Mozilla/5.0",
        "-headers", headers,
        "-i", m3u8_url,
        "-c", "copy",
        "-bsf:a", "aac_adtstoasc",
        "-movflags", "+faststart",
        "-progress", "pipe:1", "-nostats",
        output_path
    ]
    
    log_file = open(os.path.join(LOG_DIR, f"{task_id}.log"), 'w')
    start_time = time.time()
    last_bytes = 0
    last_time = start_time
    
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=log_file,
                                bufsize=1, universal_newlines=True)
        with TASK_PROCS_LOCK:
            TASK_PROCS[task_id] = proc   # 记录 PID, 供 cancel_task 真正终止

        # 累积一个 progress 块 (ffmpeg 每 N 秒输出一批 key=value)
        block = {}
        
        for raw_line in proc.stdout:
            line = raw_line.strip()
            if not line:
                # 空行 = 一个 progress 块结束
                if block:
                    # 解析这个块
                    if 'out_time_ms' in block:
                        out_time_ms = int(block['out_time_ms']) / 1000000  # 秒
                        # 估算总时长 假设视频约 1200 秒 (20分钟), 可从 log 里读但太麻烦
                        # 用 out_time / total_seconds * 100
                        estimated_total = 1200  # 默认 20 分钟
                        progress = round(min(out_time_ms / estimated_total * 100, 99.9), 1)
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
            
            # 收集 progress 块
            if '=' in line:
                k, _, v = line.partition('=')
                block[k.strip()] = v.strip()
        
        # 最后一个块
        if block:
            if 'progress' in block and block['progress'] == 'end':
                update_task(task_id, status='merging')
        
        proc.wait()
        log_file.close()
        with TASK_PROCS_LOCK:
            TASK_PROCS.pop(task_id, None)   # 进程已结束, 注销

        # 用户已取消: 不覆盖成 completed/failed, 清掉半成品退出
        if is_cancelled(task_id):
            try:
                if os.path.exists(output_path):
                    os.remove(output_path)
            except Exception:
                pass
            print(f"[FFmpeg 🛑] 已取消: {task_id}")
            return

        elapsed = time.time() - start_time
        
        if proc.returncode == 0 and os.path.exists(output_path):
            size = os.path.getsize(output_path)
            if size > 1024 * 1024:
                avg_speed = size / elapsed if elapsed > 0 else 0
                update_task(task_id, status='completed', progress=100,
                           file_size=size, last_update=time.strftime('%H:%M:%S'),
                           speed=format_speed(avg_speed))
                print(f"[FFmpeg ✅] {output_path} ({format_size(size)}, 用时{elapsed:.0f}s, 平均{format_speed(avg_speed)})")
            else:
                os.remove(output_path)
                update_task(task_id, status='failed', error='输出文件过小')
        else:
            log_content = ""
            try:
                with open(os.path.join(LOG_DIR, f"{task_id}.log")) as f:
                    log_content = f.read()[-1000:]
            except Exception:
                pass
            update_task(task_id, status='failed',
                       error=f"FFmpeg exit={proc.returncode}\n{log_content}")
    except Exception as e:
        log_file.close()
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

def download_hls_python(m3u8_url, output_path, task_id):
    """
    Python 纯代码下载 HLS (无需 ffmpeg):
    1. 下载 m3u8 播放列表
    2. 下载所有 ts 分片
    3. 合并 ts 为一个文件 (就是 .ts 格式)
    ⚠️ 如果有加密(key)，会跳过并提示安装 ffmpeg
    """
    log_path = os.path.join(LOG_DIR, f"{task_id}.log")
    
    print(f"[Python 🐍] 下载 HLS: {m3u8_url[:80]}")
    update_task(task_id, status='downloading', last_update=time.strftime('%H:%M:%S'))
    
    # 1. 下载 m3u8
    m3u8_content = http_get(m3u8_url, timeout=30)
    if not m3u8_content:
        update_task(task_id, status='failed', error='无法下载 m3u8 文件')
        return
    
    # 2. 解析
    segments, has_encryption, key_url = parse_m3u8_playlist(m3u8_url, m3u8_content)
    
    if has_encryption:
        msg = "此视频有 HLS 加密 (AES-128)，Python 无法解密。请安装 ffmpeg：opkg install ffmpeg"
        print(f"[Python ❌] {msg}")
        update_task(task_id, status='failed', error=msg)
        return
    
    if not segments:
        update_task(task_id, status='failed', error='m3u8 里没有分片')
        return
    
    print(f"[Python 📋] 共 {len(segments)} 个分片")
    
    # 3. 下载所有分片 + 合并
    safe_path = output_path
    if safe_path.endswith('.mp4'):
        safe_path = safe_path[:-4] + '.ts'
    
    total = len(segments)
    downloaded = 0
    
    try:
        with open(safe_path, 'wb') as out:
            for i, seg_url in enumerate(segments):
                if is_cancelled(task_id):   # 用户取消 → 停下载
                    out.close()
                    try:
                        os.remove(safe_path)
                    except Exception:
                        pass
                    print(f"[Python HLS 🛑] 已取消: {task_id}")
                    return
                try:
                    data = http_get(seg_url, timeout=30)
                    if data:
                        out.write(data.encode('latin-1'))
                        downloaded += 1
                except Exception as e:
                    print(f"[Python ⚠️] 分片 {i} 下载失败: {e}")
                    continue
                
                # 更新进度
                progress = round((downloaded / total) * 100, 1)
                size = os.path.getsize(safe_path) if os.path.exists(safe_path) else 0
                update_task(task_id, progress=progress, file_size=size,
                           last_update=time.strftime('%H:%M:%S'))
        
        if downloaded > 0:
            size = os.path.getsize(safe_path)
            update_task(task_id, status='completed', progress=100,
                       file_size=size, output_path=safe_path,
                       last_update=time.strftime('%H:%M:%S'))
            print(f"[Python ✅] 合成完成: {safe_path} ({format_size(size)}, {downloaded}/{total} 分片)")
            if safe_path != output_path:
                # 如果扩展名改了，更新 output_path
                update_task(task_id, output_path=safe_path)
        else:
            update_task(task_id, status='failed', error='所有分片下载失败')
            
    except Exception as e:
        update_task(task_id, status='failed', error=str(e))
        print(f"[Python ❌] 异常: {e}")

def download_file_python(url, output_path, task_id):
    """Python 下载直链文件 (mp4/mkv 等)"""
    print(f"[Python 🐍] 下载直链: {url[:80]}")
    
    try:
        req = urllib.request.Request(url, headers={
            'User-Agent': 'Mozilla/5.0',
            'Accept': '*/*',
        })
        
        downloaded = 0
        update_task(task_id, status='downloading', progress=0)
        
        with urllib.request.urlopen(req, timeout=30) as resp:
            total = int(resp.headers.get('Content-Length', 0))
            ensure_dir(os.path.dirname(output_path))
            
            with open(output_path, 'wb') as f:
                while True:
                    if is_cancelled(task_id):   # 用户取消 → 停下载
                        f.close()
                        try:
                            os.remove(output_path)
                        except Exception:
                            pass
                        print(f"[Python 🛑] 已取消: {task_id}")
                        return
                    chunk = resp.read(65536)  # 64KB
                    if not chunk:
                        break
                    f.write(chunk)
                    downloaded += len(chunk)
                    progress = round(downloaded / total * 100, 1) if total > 0 else 0
                    update_task(task_id, progress=progress, file_size=downloaded)
        
        size = os.path.getsize(output_path)
        if size > 0:
            update_task(task_id, status='completed', progress=100, file_size=size)
            print(f"[Python ✅] 下载完成: {output_path} ({format_size(size)})")
        else:
            os.remove(output_path)
            update_task(task_id, status='failed', error='文件为空')
            
    except Exception as e:
        update_task(task_id, status='failed', error=str(e))
        print(f"[Python ❌] 下载失败: {e}")

# ============= 下载任务管理 =============
def start_download(url, name, download_dir=None, engine='auto'):
    """
    启动下载任务
    引擎选择:
      - auto: m3u8走ffmpeg(有)/Python(无)；直链走Python
      - ffmpeg: 强制ffmpeg
      - python: 强制Python
    """
    if not url:
        return None, "URL必填"
    
    if not download_dir:
        download_dir = config.get('download_path', DEFAULT_DOWNLOAD_PATH)
    ensure_dir(download_dir)
    
    task_id = str(uuid.uuid4())[:8]
    safe_nm = safe_filename(name or url.split('/')[-1][:40])
    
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
        output_ext = ".mp4"
    elif is_m3u8 and engine_used == 'python':
        output_ext = ".ts"
    else:
        parsed = urlparse(url)
        ext = os.path.splitext(parsed.path)[1]
        output_ext = ext if ext and len(ext) < 5 else ".mp4"
    output_name = safe_nm + output_ext
    
    output_path = os.path.join(download_dir, output_name)
    
    # 避免重名
    counter = 1
    while os.path.exists(output_path):
        base = safe_nm + "_" + str(counter)
        output_path = os.path.join(download_dir, base + output_ext)
        counter += 1
    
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
    
    tasks = load_tasks()
    tasks.insert(0, task)
    save_tasks(tasks)
    update_task(task_id, status='downloading')
    
    # 启动下载线程
    def run():
        if engine_used == 'ffmpeg':
            download_with_ffmpeg(url, output_path, task_id)
        elif is_m3u8:
            download_hls_python(url, output_path, task_id)
        else:
            download_file_python(url, output_path, task_id)
    
    threading.Thread(target=run, daemon=True).start()
    
    return task, None

def cancel_task(task_id):
    task = get_task_by_id(task_id)
    if not task:
        return False
    # 先标记取消 (python 下载循环会轮询该状态自行停止)
    update_task(task_id, status='cancelled',
                last_update=time.strftime('%H:%M:%S'))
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
    
    def do_GET(self):
        parsed = urlparse(self.path)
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
            results = search_video(kw, sid_list, include_adult=include_adult)
            return {"keyword": kw, "results": results, "count": len(results)}
        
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
                episodes = parse_episodes(detail, src['name'])
                return {"detail": detail, "episodes": episodes, "source_name": src['name']}
            return {"error": "Not found"}
        
        # === 任务 ===
        elif path == '/api/tasks':
            tasks = load_tasks()
            save_tasks(tasks)
            running = [t for t in tasks if t['status'] in ('downloading','pending','paused','merging')]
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
            return {"config": config}
        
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
            if not url:
                return {"success": False, "error": "URL必填"}
            try:
                url = urllib.parse.unquote(url)
            except Exception:
                pass
            task, err = start_download(url, name or 'unknown', engine=engine)
            if err:
                return {"success": False, "error": err}
            return {"success": True, "task": task}
        
        elif path == '/api/download-batch':
            episodes = data.get('episodes', [])
            if not episodes:
                return {"success": False, "error": "episodes required"}
            created = []
            for ep in episodes:
                task, _ = start_download(
                    ep.get('url', ''),
                    ep.get('name', 'unknown')
                )
                if task:
                    created.append(task)
            return {"success": True, "count": len(created), "tasks": created}
        
        # === 任务控制 ===
        elif path == '/api/cancel':
            return {"success": cancel_task(data.get('id', ''))}
        
        # === 配置 ===
        elif path == '/api/config':
            for k, v in data.items():
                config[k] = str(v)
            ok, err = save_config()
            if not ok:
                return {"success": False, "error": err}
            return {"success": True, "config": config}
        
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
    
    print(f"\n{'='*55}")
    print(f"  🎬 OpenWrt Video Downloader v3.0")
    print(f"  🔌 API:    http://{host}:{port}")
    print(f"  📁 下载:   {config.get('download_path', DEFAULT_DOWNLOAD_PATH)}")
    print(f"  🔧 源:     {len(load_sources())} 个 ({len(get_enabled_sources())} 启用)")
    _ff = find_ffmpeg()
    print(f"  🎞️ FFmpeg: {'✅ ' + subprocess.run([_ff,'-version'],capture_output=True).stdout.decode(errors='ignore').splitlines()[0] if _ff else '❌ 未安装'}")
    print(f"{'='*55}\n")
    
    server = SafeHTTPServer((host, port), Handler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n🛑 Shutting down...")
        server.server_close()

if __name__ == '__main__':
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8899
    host = sys.argv[2] if len(sys.argv) > 2 else '127.0.0.1'
    run_server(host, port)

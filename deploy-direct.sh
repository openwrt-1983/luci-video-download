#!/usr/bin/env bash
# ============================================================
# luci-video-download 免编译直部署脚本  (OP21 ~ OP24 通用)
# ------------------------------------------------------------
# 核心思路: 有 SSH 权限就直接传文件, 根本不需要 SDK 编译 IPK。
# 按 OpenWrt 标准路径部署: /etc/config、/etc/init.d、/usr/bin 可执行脚本、
# /usr/lib/lua/luci/... controller/view 全部保持官方位置, 不做搬家/软链。
# 只有没有标准出处的运行数据(任务/日志/封面缓存/源列表)放 /usr/videodownload。
# 下载分片缓存跟随下载目录, 放下载盘/.vdcache, 不进 /usr/videodownload。
#
# 两种用法:
#   1) 从开发机远程推送 (推荐, 本机跑):
#        bash deploy-direct.sh <设备IP> [用户] [密码]
#        例: bash deploy-direct.sh 192.168.1.251 root admin
#
#   2) 在设备本地跑 (源码目录已拷到设备):
#        bash deploy-direct.sh --local
#
# 依赖: 远程模式需要 python3 + paramiko (脚本自动检测并尝试安装)
#       本地模式只需要系统自带的 cp/mkdir
# ============================================================
set -e

SRC_DIR="$(cd "$(dirname "$0")" && pwd)"

# 目标路径 (与 Makefile install 段完全一致)
DST_BIN=/usr/bin/video_downloader.py
DST_INIT=/etc/init.d/videodownload
DST_CFG=/etc/config/videodownload
DST_SRC=/usr/videodownload/videodownload_sources.json
DST_CTRL=/usr/lib/lua/luci/controller/videodownload.lua
DST_VIEW=/usr/lib/lua/luci/view/videodownload/htm.htm

echo "=========================================="
echo "  luci-video-download 免编译直部署"
echo "  源码目录: $SRC_DIR"
echo "=========================================="

# ---------- 本地模式 ----------
if [ "$1" = "--local" ]; then
    echo "[模式] 设备本地部署"
    install -d /usr/bin /etc/init.d /etc/config \
        /usr/lib/lua/luci/controller /usr/lib/lua/luci/view/videodownload \
        /usr/videodownload/logs /usr/videodownload/pic_cache /mnt/sdc1/downloads/.vdcache
    install -m 755 "$SRC_DIR/files/video_downloader.py" "$DST_BIN"
    install -m 755 "$SRC_DIR/root/etc/init.d/videodownload" "$DST_INIT"
    # 主配置已存在就绝不覆盖, 只保留原路径
    [ -f "$DST_CFG" ] || install -m 644 "$SRC_DIR/root/etc/config/videodownload" "$DST_CFG"
    install -m 644 "$SRC_DIR/luasrc/controller/videodownload.lua" "$DST_CTRL"
    install -m 644 "$SRC_DIR/luasrc/view/videodownload/htm.htm" "$DST_VIEW"
    # 新路径源列表: 旧路径有就迁, 否则用源码里的活源配置。后端启动也会自愈迁移一次。
    if [ ! -f "$DST_SRC" ]; then
        if [ -f /etc/config/videodownload_sources.json ]; then
            cp /etc/config/videodownload_sources.json "$DST_SRC"
        elif [ -f "$SRC_DIR/活源配置-2026-12-11.json" ]; then
            install -m 644 "$SRC_DIR/活源配置-2026-12-11.json" "$DST_SRC"
        fi
    fi
    # 刷机备份清单: 放 OpenWrt 官方的 /lib/upgrade/keep.d/, 完全不碰 /etc/sysupgrade.conf
    mkdir -p /lib/upgrade/keep.d
    cp "$SRC_DIR/files/keep.d-luci-video-download" /lib/upgrade/keep.d/luci-video-download
    # LuCI 字节码缓存(/tmp/luci-modulecache)会让改过的 controller 一直不生效, 必须先清再重启网页服务
    rm -rf /tmp/luci-modulecache /tmp/luci-indexcache* 2>/dev/null || true
    /etc/init.d/uhttpd restart 2>/dev/null || true
    /etc/init.d/videodownload enable 2>/dev/null || true
    /etc/init.d/videodownload restart 2>/dev/null || /etc/init.d/videodownload start
    echo "✅ 完成。验证: curl 'http://127.0.0.1:8899/api/config'"
    exit 0
fi

# ---------- 远程模式 ----------
HOST="${1:?用法: bash deploy-direct.sh <设备IP> [用户] [密码]}"
USER="${2:-root}"
PASS="${3:-admin}"

echo "[模式] 远程推送 -> $USER@$HOST"

# 确保 paramiko 可用
python3 -c "import paramiko" 2>/dev/null || {
    echo "安装 paramiko..."
    pip3 install paramiko -q 2>&1 | tail -3 || python3 -m pip install paramiko -q 2>&1 | tail -3
}

python3 - "$HOST" "$USER" "$PASS" "$SRC_DIR" <<'PYEOF'
import sys, os, time
import paramiko

host, user, pwd, src = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]

c = paramiko.SSHClient()
c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect(host, 22, user, pwd, timeout=12)

def run(cmd, quiet=False):
    i, o, e = c.exec_command(cmd, timeout=90)
    out, err = o.read().decode('utf-8','ignore'), e.read().decode('utf-8','ignore')
    if not quiet:
        if out.strip(): print(out.strip())
        if err.strip(): print("  [err]", err.strip()[:200])
    return out, err

print("\n[1/6] 创建目录 + 写 keep.d 刷机备份清单(不碰 /etc/sysupgrade.conf)...")
run("mkdir -p /usr/bin /etc/init.d /etc/config /usr/lib/lua/luci/controller "
    "/usr/lib/lua/luci/view/videodownload /usr/videodownload/logs /usr/videodownload/pic_cache "
    "/mnt/sdc1/downloads/.vdcache /lib/upgrade/keep.d")

print("[2/6] 复制程序与启动脚本...")
sftp = c.open_sftp()
files = [
    (os.path.join(src,'files/video_downloader.py'), '/usr/bin/video_downloader.py', 0o755),
    (os.path.join(src,'root/etc/init.d/videodownload'), '/etc/init.d/videodownload', 0o755),
    (os.path.join(src,'luasrc/controller/videodownload.lua'), '/usr/lib/lua/luci/controller/videodownload.lua', 0o644),
    (os.path.join(src,'luasrc/view/videodownload/htm.htm'), '/usr/lib/lua/luci/view/videodownload/htm.htm', 0o644),
    (os.path.join(src,'files/keep.d-luci-video-download'), '/lib/upgrade/keep.d/luci-video-download', 0o644),
    (os.path.join(src,'files/SYSUPGRADE-README.txt'), '/usr/videodownload/SYSUPGRADE-README.txt', 0o644),
]
for local, remote, mode in files:
    sftp.put(local, remote)
    sftp.chmod(remote, mode)
    print("  ✅", remote)
# 主配置绝不覆盖: 已存在就跳过, 只保留 /etc/config 原路径
cfg_local = os.path.join(src, 'root/etc/config/videodownload')
cfg_remote = '/etc/config/videodownload'
try:
    sftp.stat(cfg_remote)
    print("  ⏭️ 保留已有主配置:", cfg_remote)
except IOError:
    sftp.put(cfg_local, cfg_remote)
    sftp.chmod(cfg_remote, 0o644)
    print("  ✅ 新建主配置:", cfg_remote)

print("[3/6] 写入活源配置 (仅当不存在, 不覆盖你已有的源)...")
# 从源码 DEFAULT_SOURCES 动态生成插件原生 sources.json (正确格式)
sys.path.insert(0, os.path.join(src, 'files'))
try:
    import video_downloader as vd
    import json
    with open('/tmp/vd_sources.json', 'w') as f:
        json.dump(vd.DEFAULT_SOURCES, f, ensure_ascii=False, indent=2)
    sftp.put('/tmp/vd_sources.json', '/tmp/vd_sources.json')
    # 新路径 /usr/videodownload 优先; 旧路径 /etc/config 存在就先迁过去(兼容老设备), 都没有才写默认源
    run("[ -f /usr/videodownload/videodownload_sources.json ] || "
        "{ if [ -f /etc/config/videodownload_sources.json ]; then "
        "cp /etc/config/videodownload_sources.json /usr/videodownload/videodownload_sources.json; "
        "else cp /tmp/vd_sources.json /usr/videodownload/videodownload_sources.json; fi; }; "
        "rm -f /tmp/vd_sources.json")
    out,_ = run("python3 -c \"import json;print(len(json.load(open('/usr/videodownload/videodownload_sources.json'))))\" 2>/dev/null")
    print("  默认活源:", len(vd.DEFAULT_SOURCES), "个 | 设备当前源:", out.strip() or "?")
except Exception as ex:
    print("  ⚠️ 生成源配置失败(不影响已有源):", str(ex)[:100])
sftp.close()

print("[4/6] 检查 UCI 主配置 (只读, 不覆盖你的配置)...")
out,_ = run("uci show videodownload.main 2>/dev/null | head -20")
print("  ", out.strip().replace('\n', ' | ') or "未配置, 后端使用默认值")

print("[5/6] 启动服务 (含清 LuCI 字节码缓存, 否则 controller 改动不生效)...")
run("rm -rf /tmp/luci-modulecache /tmp/luci-indexcache* 2>/dev/null; "
    "/etc/init.d/uhttpd restart 2>/dev/null; "
    "/etc/init.d/videodownload enable 2>/dev/null; "
    "/etc/init.d/videodownload restart 2>/dev/null || /etc/init.d/videodownload start; "
    "sleep 3")

print("[6/6] 验证后端与搜索...")
out,_ = run("ps | grep video_downloader.py | grep -v grep | head -1")
print("  进程:", out.strip()[:120] or "❌ 未启动")
out,_ = run("netstat -tln 2>/dev/null | grep 8899 | head -1")
print("  监听:", out.strip()[:120] or "❌ 未监听")
out,_ = run("curl -sS -m 40 'http://127.0.0.1:8899/api/search?keyword=%E7%88%B1%E6%8B%BC%E4%BC%9A%E8%B5%A2' "
            "-o /tmp/vd_verify.json -w '%{http_code}' 2>/dev/null")
print("  搜索HTTP:", out.strip())
out,_ = run("python3 -c \"import json;d=json.load(open('/tmp/vd_verify.json'));"
            "print('结果数:',d.get('count'),'| 首条:',"
            "(d.get('results') or [{}])[0].get('title','') if d.get('results') else '-')\" 2>/dev/null")
print("  ", out.strip())

c.close()
print("\n==========================================")
print("  ✅ 部署完成 -> http://%s/cgi-bin/luci/  (服务→影视下载)" % host)
print("==========================================")
PYEOF

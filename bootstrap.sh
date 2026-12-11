#!/bin/sh
# ============================================================
# luci-video-download - 一键安装脚本 (路由器端直接执行)
# 用法: wget -O - https://raw.githubusercontent.com/openwrt-1983/luci-video-download/main/install.sh | sh
# 或:   curl -sL https://raw.githubusercontent.com/openwrt-1983/luci-video-download/main/install.sh | sh
# ============================================================
set -e

REPO="https://raw.githubusercontent.com/openwrt-1983/luci-video-download/main"
TMPDIR="/tmp/lvd-install-$$"

echo "=========================================="
echo "  🎬 luci-video-download v3.2.0"
echo "  📦 OpenWrt 一键安装 (无需 ipk)"
echo "=========================================="
echo ""

# ===== 1. 装依赖 =====
echo "📦 安装依赖..."
opkg update 2>/dev/null || true

echo "  python3-light python3-uuid python3-json python3-urllib ..."
opkg install python3-light python3-uuid python3-json python3-urllib 2>&1 | tail -2

echo "  ffmpeg ..."
opkg install ffmpeg 2>&1 | tail -2

echo "  luci-base ..."
opkg install luci-base 2>/dev/null || true

if ! command -v python3 &>/dev/null; then
    echo "❌ python3 没装上, 退出"
    exit 1
fi
if ! command -v ffmpeg &>/dev/null; then
    echo "❌ ffmpeg 没装上, 退出"
    exit 1
fi
echo "  ✅ 依赖 OK"

# ===== 2. 下载源码 =====
echo ""
echo "📥 下载源码..."
mkdir -p "$TMPDIR"

download() {
    local url="$1" local out="$2"
    if command -v wget &>/dev/null; then
        wget -q -O "$out" "$url" 2>/dev/null || return 1
    elif command -v curl &>/dev/null; then
        curl -sL "$url" -o "$out" 2>/dev/null || return 1
    else
        echo "  ❌ 既没有 wget 也没有 curl"
        return 1
    fi
}

download "$REPO/files/video_downloader.py"        "$TMPDIR/video_downloader.py"        || { echo "❌ 下载失败"; exit 1; }
download "$REPO/root/etc/init.d/videodownload"    "$TMPDIR/videodownload.init"         || exit 1
download "$REPO/root/etc/config/videodownload"    "$TMPDIR/videodownload.config"        || exit 1
download "$REPO/luasrc/controller/videodownload.lua" "$TMPDIR/videodownload.lua"       || exit 1
download "$REPO/luasrc/view/videodownload/htm.htm"   "$TMPDIR/htm.htm"                  || exit 1

echo "  ✅ 下载完成"

# ===== 3. 安装 =====
echo ""
echo "📁 安装文件..."

install -m 755 "$TMPDIR/video_downloader.py"        /usr/bin/video_downloader.py
echo "  ✅ /usr/bin/video_downloader.py"

install -m 755 "$TMPDIR/videodownload.init"        /etc/init.d/videodownload
echo "  ✅ /etc/init.d/videodownload"

if [ ! -f /etc/config/videodownload ]; then
    install -m 644 "$TMPDIR/videodownload.config"   /etc/config/videodownload
    echo "  ✅ /etc/config/videodownload (新安装)"
else
    echo "  ℹ️  /etc/config/videodownload 已存在, 保留"
fi

install -d /usr/lib/lua/luci/controller
install -d /usr/lib/lua/luci/view/videodownload
install -m 644 "$TMPDIR/videodownload.lua"          /usr/lib/lua/luci/controller/videodownload.lua
install -m 644 "$TMPDIR/htm.htm"                    /usr/lib/lua/luci/view/videodownload/htm.htm
echo "  ✅ LUCI 界面"

# 默认源
if [ ! -f /etc/config/videodownload_sources.json ]; then
    cat > /etc/config/videodownload_sources.json << 'EOF'
[
  {"id":"src_sojson","name":"SoJson","enabled":true,"search_url":"https://api.vod.sojson.com/api/vod/?ac=list&wd={keyword}","detail_url":"https://api.vod.sojson.com/api/vod/?ac=detail&ids={id}","timeout":8},
  {"id":"src_aikan","name":"AiKanVOD","enabled":true,"search_url":"https://api.aikanvod.com/api.php/provide/vod/?ac=list&wd={keyword}","detail_url":"https://api.aikanvod.com/api.php/provide/vod/?ac=detail&ids={id}","timeout":8}
]
EOF
    echo "  ✅ 默认源"
fi

mkdir -p /mnt/sdb1/downloads /tmp/videodownload /tmp/videodownload/logs
echo "  ✅ 下载目录: /mnt/sdb1/downloads"

# ===== 4. 启动 =====
echo ""
echo "🚀 启动服务..."
/etc/init.d/videodownload enable 2>/dev/null
/etc/init.d/videodownload restart 2>/dev/null || /etc/init.d/videodownload start

sleep 1
if /etc/init.d/videodownload running 2>/dev/null; then
    echo "  ✅ 运行中!"
else
    echo "  ⚠️  可能没起来, 检查: logread | grep -i video"
fi

# ===== 5. 清理 =====
rm -rf "$TMPDIR"

echo ""
echo "=========================================="
echo "  ✅ 安装完成!"
echo "=========================================="
echo ""
echo "🌐 LUCI: http://$(ip -4 addr show br-lan 2>/dev/null | grep -oP '(?<=inet\s)\d+(\.\d+){3}' | head -1)/ → 服务 → 影视下载"
echo ""
echo "🛠️:"
echo "  /etc/init.d/videodownload start|stop|restart"
echo "  logread -f | grep -i video"
echo "  ps | grep video_downloader"
echo ""
echo "📂 下载目录: /mnt/sdb1/downloads"
echo "=========================================="

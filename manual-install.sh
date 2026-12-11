#!/bin/sh
# ========================================================
# luci-video-download - 路由器直接安装 (绕开 opkg)
# 用法: 在路由器上直接 sh 本脚本
# ========================================================
set -e

echo "=========================================="
echo "  🎬 luci-video-download 直接安装"
echo "=========================================="
echo ""

# ===== 1. 装依赖 =====
echo "📦 装依赖..."
opkg update 2>/dev/null || true
opkg install python3-light python3-uuid python3-json python3-urllib ffmpeg luci-base 2>&1 | tail -3

if ! command -v python3 || ! command -v ffmpeg; then
    echo "❌ 依赖没装全"
    exit 1
fi
echo "  ✅ python3 + ffmpeg OK"

# ===== 2. 手动解包安装 =====
IPK="/tmp/luci-video-download_3.2.0-1_all.ipk"

if [ ! -f "$IPK" ]; then
    echo "❌ $IPK 不存在"
    exit 1
fi

WORK=/tmp/lvd-manual-install
rm -rf "$WORK" && mkdir -p "$WORK"
cd "$WORK"

echo ""
echo "📦 解包 ipk..."

# ar 解
ar x "$IPK"

# 判断是 xz 还是 gz
if [ -f control.tar.xz ]; then
    echo "  (xz 压缩)"
    tar xJf control.tar.xz
    tar xJf data.tar.xz
elif [ -f control.tar.gz ]; then
    echo "  (gz 压缩)"
    tar xzf control.tar.gz
    tar xzf data.tar.gz
else
    echo "❌ 找不到 control.tar 或 data.tar"
    ls -la
    exit 1
fi

echo ""
echo "📋 包信息:"
cat ./control
echo ""

# ===== 3. 拷贝文件 =====
echo "📁 安装文件..."

install -m 755 ./usr/bin/video_downloader.py        /usr/bin/video_downloader.py
echo "  ✅ /usr/bin/video_downloader.py"

install -m 755 ./etc/init.d/videodownload            /etc/init.d/videodownload
echo "  ✅ /etc/init.d/videodownload"

if [ ! -f /etc/config/videodownload ]; then
    install -m 644 ./etc/config/videodownload        /etc/config/videodownload
    echo "  ✅ /etc/config/videodownload (新安装)"
else
    echo "  ℹ️  /etc/config/videodownload 已存在, 不动"
fi

install -d /usr/lib/lua/luci/controller
install -d /usr/lib/lua/luci/view/videodownload
install -m 644 ./usr/lib/lua/luci/controller/videodownload.lua  /usr/lib/lua/luci/controller/videodownload.lua
install -m 644 ./usr/lib/lua/luci/view/videodownload/htm.htm    /usr/lib/lua/luci/view/videodownload/htm.htm
echo "  ✅ LUCI 界面"

# ===== 4. postinst =====
echo ""
echo "🚀 执行 postinst..."
if [ -f ./postinst ]; then
    sh ./postinst
fi

mkdir -p /mnt/sdb1/downloads /tmp/videodownload /tmp/videodownload/logs

# ===== 5. 启动 =====
echo ""
echo "🔄 启动服务..."
/etc/init.d/videodownload enable
/etc/init.d/videodownload restart 2>/dev/null || /etc/init.d/videodownload start

sleep 1
if /etc/init.d/videodownload running 2>/dev/null; then
    echo "  ✅ 运行中!"
else
    echo "  ⚠️  检查 logread | grep -i video"
fi

# ===== 清理 =====
rm -rf "$WORK"

echo ""
echo "=========================================="
echo "  ✅ 安装完成 (手动方式)"
echo "=========================================="
echo ""
echo "🌐 LUCI: http://路由器IP → 服务 → 影视下载"
echo "🛠️: /etc/init.d/videodownload start|stop|restart"
echo "📂: /mnt/sdb1/downloads"
echo "=========================================="

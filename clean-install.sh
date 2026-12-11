#!/bin/sh
# 彻底清理旧版 + 重装
set -e

echo "🧹 清理旧版..."
opkg remove luci-video-download --force-remove 2>/dev/null || true
rm -rf /usr/lib/lua/luci/view/videodownload
rm -f /usr/lib/lua/luci/controller/videodownload.lua
rm -f /etc/init.d/videodownload
rm -f /usr/bin/video_downloader.py
rm -f /etc/config/videodownload
rm -rf /tmp/luci-* /tmp/runtime-* /tmp/luci-modulecache

echo "📦 安装依赖..."
opkg update 2>/dev/null || true
opkg install python3-light python3-uuid python3-json python3-urllib ffmpeg luci-base 2>/dev/null || true

echo "⬇️ 下载 IPK..."
wget -O /tmp/lvd.ipk "https://github.com/openwrt-1983/luci-video-download/releases/download/v3.2.0/luci-video-download_3.2.0-1_x86_64.ipk"

echo "🔧 安装..."
opkg install /tmp/lvd.ipk

echo "🔄 重启 LUCI..."
/etc/init.d/uhttpd restart

echo ""
echo "✅ 完成! 浏览器里:"
echo "   1. 按 Ctrl+Shift+R (或 Cmd+Shift+R) 强制刷新"
echo "   2. 进入 服务 → 影视下载"
echo "   3. 看看 顶部导航(网络/服务/状态/系统) 还在不在"

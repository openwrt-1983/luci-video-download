#!/bin/sh
# 卸载 luci-video-download 并清理所有残留文件
# 用法: sh uninstall.sh
set -e

echo "🛑 1. 停止并禁用服务..."
/etc/init.d/videodownload stop 2>/dev/null || true
/etc/init.d/videodownload disable 2>/dev/null || true
killall video_downloader.py 2>/dev/null || true

echo "🧹 2. opkg 卸载..."
opkg remove luci-video-download --force-remove 2>/dev/null || true

echo "🧹 3. 清理残留文件与 LuCI 缓存..."
rm -rf /usr/lib/lua/luci/view/videodownload
rm -f /usr/lib/lua/luci/controller/videodownload.lua
rm -f /etc/init.d/videodownload
rm -f /usr/bin/video_downloader.py
rm -f /etc/config/videodownload /etc/config/videodownload_sources.json
rm -rf /tmp/luci-* /tmp/runtime-* /tmp/luci-modulecache /tmp/videodownload

echo "🔄 4. 重启 LuCI..."
/etc/init.d/uhttpd restart 2>/dev/null || true

echo ""
echo "✅ 卸载清理完成。可重新登录 LuCI 确认菜单里已无「影视下载」。"

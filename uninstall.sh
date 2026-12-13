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

echo "🧹 3. 清理程序文件与 LuCI 缓存 (用户数据一律保留)..."
rm -rf /usr/lib/lua/luci/view/videodownload
rm -f /usr/lib/lua/luci/controller/videodownload.lua
rm -f /etc/init.d/videodownload
rm -f /usr/bin/video_downloader.py
# 阿龙明确要求: /usr/videodownload 里的源列表/任务/封面缓存/搜索历史/版本文件全部保留,
# 连卸载都不删 —— 误卸载再装回, 源和任务原样还在。sysupgrade.conf 备份条目也保留。
# 下载成品 (/mnt/sdc1/downloads 下的视频) 和分片缓存 (.vdcache) 同样不删。
rm -rf /tmp/luci-* /tmp/runtime-* /tmp/luci-modulecache /tmp/videodownload

echo "🔄 4. 重启 LuCI..."
/etc/init.d/uhttpd restart 2>/dev/null || true

echo ""
echo "✅ 卸载清理完成。可重新登录 LuCI 确认菜单里已无「影视下载」。"

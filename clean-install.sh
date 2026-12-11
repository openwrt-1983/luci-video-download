#!/bin/sh
# 彻底卸载旧版 + 清理 + 重装指定 IPK
# 用法:
#   sh clean-install.sh [IPK路径]
# 不传参数时默认用 /tmp/luci-video-download_3.2.1-1_x86_64.ipk
set -e

IPK="${1:-/tmp/luci-video-download_3.2.1-1_x86_64.ipk}"

echo "🧹 1. 停止服务 + 卸载旧版..."
/etc/init.d/videodownload stop 2>/dev/null || true
/etc/init.d/videodownload disable 2>/dev/null || true
opkg remove luci-video-download --force-remove 2>/dev/null || true
killall video_downloader.py 2>/dev/null || true

echo "🧹 2. 清理残留文件 (含 LuCI 缓存)..."
rm -rf /usr/lib/lua/luci/view/videodownload
rm -f /usr/lib/lua/luci/controller/videodownload.lua
rm -f /etc/init.d/videodownload
rm -f /usr/bin/video_downloader.py
rm -f /etc/config/videodownload /etc/config/videodownload_sources.json
rm -rf /tmp/luci-* /tmp/runtime-* /tmp/luci-modulecache /tmp/videodownload

echo "📦 3. 安装依赖 (python3-uuid 必须; json 是内置无需装)..."
opkg update 2>/dev/null || true
opkg install python3-light python3-uuid python3-urllib ffmpeg luci-base 2>/dev/null || true

if [ ! -f "$IPK" ]; then
  echo "❌ 找不到 IPK: $IPK"
  echo "   请先把 luci-video-download_3.2.1-1_x86_64.ipk 传到 /tmp/"
  exit 1
fi

echo "🔧 4. 安装 $IPK ..."
opkg install "$IPK"

echo "🔄 5. 启动服务 + 重启界面..."
/etc/init.d/videodownload enable
/etc/init.d/videodownload start
/etc/init.d/uhttpd restart
sleep 2

echo ""
echo "=== 6. 验证后端 (应返回带 ffmpeg_installed 的 JSON) ==="
curl -s http://127.0.0.1:8899/api/system; echo
echo ""
echo "✅ 完成! 浏览器按 Ctrl+Shift+R 强制刷新后进入 服务 → 影视下载"

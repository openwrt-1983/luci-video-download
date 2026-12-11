#!/bin/sh
# =============================================
# OpenWrt Video Downloader v3.2 - 安装脚本
# 依赖: python3-light + python3-uuid + python3-json + python3-urllib + ffmpeg (均为必须)
# 直链下载: Python
# m3u8下载: FFmpeg (自动解密+下载分片+合并+封装MP4)
# =============================================
set -e

echo "=========================================="
echo "  🎬 OpenWrt 影视下载管理器 v3.2"
echo "  📦 必须依赖: python3 + ffmpeg"
echo "=========================================="
echo ""

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

# ===== 安装依赖 =====
echo "📦 安装依赖..."
if command -v opkg &>/dev/null; then
	opkg update 2>/dev/null || true
	
	# ===== 必须 1: python3 =====
	echo "  🔴 [必须] python3-light python3-uuid python3-json python3-urllib ..."
	if ! opkg install python3-light python3-uuid python3-json python3-urllib 2>/dev/null; then
		echo "     ❌ python3 安装失败！必须要有"
		exit 1
	fi
	
	# ===== 必须 2: ffmpeg =====
	echo "  🔴 [必须] ffmpeg (m3u8自动合成MP4) ..."
	if ! opkg install ffmpeg 2>/dev/null; then
		echo "     ❌ ffmpeg 安装失败！这是下载合成的核心"
		echo "     💡 如果flash紧张, 可装到U盘: opkg install ffmpeg --dest /mnt/sda1"
		exit 1
	fi
	echo "     ✅ FFmpeg 安装成功"
	
	echo "  📦 luci-base ..."
	opkg install luci-base 2>/dev/null || true
else
	echo "  ℹ️  非 OpenWrt, 跳过 opkg"
fi

echo ""
echo "📁 拷贝文件..."

install -m 755 "$SCRIPT_DIR/files/video_downloader.py" /usr/bin/video_downloader.py
echo "  ✅ /usr/bin/video_downloader.py"

install -m 755 "$SCRIPT_DIR/root/etc/init.d/videodownload" /etc/init.d/videodownload
echo "  ✅ /etc/init.d/videodownload"

[ -f /etc/config/videodownload ] || cp "$SCRIPT_DIR/root/etc/config/videodownload" /etc/config/videodownload
echo "  ✅ /etc/config/videodownload"

# 默认源 (v3.0+)
if [ ! -f /etc/config/videodownload_sources.json ]; then
	cat > /etc/config/videodownload_sources.json << 'EOF'
[
  {"id":"src_sojson","name":"SoJson综合源","enabled":true,"search_url":"https://api.vod.sojson.com/api/vod/?ac=list&wd={keyword}","detail_url":"https://api.vod.sojson.com/api/vod/?ac=detail&ids={id}","timeout":8},
  {"id":"src_aikan","name":"AiKanVOD","enabled":true,"search_url":"https://api.aikanvod.com/api.php/provide/vod/?ac=list&wd={keyword}","detail_url":"https://api.aikanvod.com/api.php/provide/vod/?ac=detail&ids={id}","timeout":8}
]
EOF
	echo "  ✅ 默认源 (2个)"
fi

install -d /usr/lib/lua/luci/controller /usr/lib/lua/luci/view/videodownload
install -m 644 "$SCRIPT_DIR/luasrc/controller/videodownload.lua" /usr/lib/lua/luci/controller/videodownload.lua
install -m 644 "$SCRIPT_DIR/luasrc/view/videodownload/htm.htm" /usr/lib/lua/luci/view/videodownload/htm.htm
echo "  ✅ LUCI 界面"

mkdir -p /mnt/sdb1/downloads /tmp/videodownload /tmp/videodownload/logs
echo "  ✅ 下载目录: /mnt/sdb1/downloads"

echo ""
echo "🚀 启动服务..."
/etc/init.d/videodownload enable 2>/dev/null
/etc/init.d/videodownload restart 2>/dev/null || /etc/init.d/videodownload start

sleep 1
if /etc/init.d/videodownload running 2>/dev/null; then
	echo "  ✅ 运行中!"
else
	echo "  ⚠️  检查: logread | grep video"
fi

echo ""
echo "=========================================="
echo "  ✅ 安装完成!"
echo "=========================================="
echo ""
echo "📚 依赖 (全部必须):"
echo ""
echo "  🔴 python3-light + python3-uuid + python3-json + python3-urllib"
echo "  🔴 ffmpeg (自动下载+解密+合并+封装MP4)"
echo "  🟢 直链(mp4/mkv): Python 直接下, 无需 ffmpeg"
echo ""
echo "🌐 LUCI: http://路由器IP → 服务 → 影视下载"
echo ""
echo "🛠️: /etc/init.d/videodownload start|stop|restart"
echo "   logread -f | grep video"
echo "=========================================="

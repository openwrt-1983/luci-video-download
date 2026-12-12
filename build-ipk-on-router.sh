#!/bin/sh
# ================================================================
# 在路由器上生成 luci-video-download 的 ipk
# 用法: wget -O - https://raw.githubusercontent.com/openwrt-1983/luci-video-download/main/build-ipk-on-router.sh | sh
# 然后: opkg install /tmp/luci-video-download_3.2.1-1_all.ipk
# ================================================================
set -e

REPO="https://raw.githubusercontent.com/openwrt-1983/luci-video-download/main"
PKG_NAME="luci-video-download"
PKG_VER="3.2.1-1"
WORK=/tmp/lvd-build

echo "=========================================="
echo "  🎬 在路由器上打 ipk"
echo "=========================================="
echo ""

# ===== 1. 装工具 =====
echo "📦 装依赖 (opkg + tar + xz)..."
opkg update 2>/dev/null || true
opkg install tar xz 2>/dev/null || true
opkg install python3-light python3-uuid python3-urllib ffmpeg luci-base 2>&1 | tail -2
echo "  ✅"

# ===== 2. 下载源码 =====
echo ""
echo "📥 下载源码..."
rm -rf "$WORK" && mkdir -p "$WORK/pkg/DEBIAN" \
  "$WORK/pkg/usr/bin" \
  "$WORK/pkg/etc/init.d" \
  "$WORK/pkg/etc/config" \
  "$WORK/pkg/usr/lib/lua/luci/controller" \
  "$WORK/pkg/usr/lib/lua/luci/view/videodownload"

download() {
  wget -q -O "$2" "$1" || curl -sL "$1" -o "$2" || { echo "❌ 下载 $1 失败"; exit 1; }
}

download "$REPO/files/video_downloader.py"           "$WORK/pkg/usr/bin/video_downloader.py"
download "$REPO/root/etc/init.d/videodownload"       "$WORK/pkg/etc/init.d/videodownload"
download "$REPO/root/etc/config/videodownload"       "$WORK/pkg/etc/config/videodownload"
download "$REPO/luasrc/controller/videodownload.lua" "$WORK/pkg/usr/lib/lua/luci/controller/videodownload.lua"
download "$REPO/luasrc/view/videodownload/htm.htm"   "$WORK/pkg/usr/lib/lua/luci/view/videodownload/htm.htm"
echo "  ✅"

# ===== 3. 设置权限 =====
echo ""
echo "🔧 设置权限..."
chmod 755 "$WORK/pkg/usr/bin/video_downloader.py"
chmod 755 "$WORK/pkg/etc/init.d/videodownload"
chmod 644 "$WORK/pkg/etc/config/videodownload"
chmod 644 "$WORK/pkg/usr/lib/lua/luci/controller/videodownload.lua"
chmod 644 "$WORK/pkg/usr/lib/lua/luci/view/videodownload/htm.htm"
echo "  ✅"

# ===== 4. 写 control =====
echo ""
echo "📝 写 DEBIAN/control..."

total_size=$(du -sb "$WORK/pkg" --exclude="$WORK/pkg/DEBIAN" 2>/dev/null | cut -f1 || echo 95000)
installed_kb=$((total_size / 1024))

cat > "$WORK/pkg/DEBIAN/control" << EOF
Package: $PKG_NAME
Version: $PKG_VER
Section: luci
Priority: optional
Architecture: all
Maintainer: openwrt-1983
Installed-Size: $installed_kb
Depends: python3-light, python3-uuid, python3-urllib, ffmpeg, luci-base
Source: https://github.com/openwrt-1983/luci-video-download
Conffiles:
 /etc/config/videodownload
Description: OpenWrt Video Downloader
 Multi-source video downloader with LUCI web interface.
 FFmpeg auto m3u8 decrypt and merge to MP4. TVBox subscription import.
 Download to NAS/USB, playback on TV via LAN share.
EOF

# postinst
cat > "$WORK/pkg/DEBIAN/postinst" << 'EOF'
#!/bin/sh
# 镜像构建期(host)不执行, 只在真机安装后执行
[ -n "${IPKG_INSTROOT}" ] && exit 0
LOG=/tmp/videodownload-install.log
: > "$LOG"

# 1) 下载目录
mkdir -p /mnt/sdb1/downloads /tmp/videodownload

# 2) 清 LuCI 服务端缓存(否则 uhttpd 跑旧 controller.lua, 改动不生效)
#    官方做法: OpenWrt 论坛 jow/hnyman
rm -rf /tmp/luci-modulecache /tmp/luci-templatecache /tmp/luci-indexcache

# 3) uhttpd: 开机自启 + 立即重启(重新加载新 lua/htm)
/etc/init.d/uhttpd enable  >>"$LOG" 2>&1
/etc/init.d/uhttpd restart >>"$LOG" 2>&1

# 4) videodownload: 开机自启 + 立即启动(全新安装/升级都强制启用)
#    用 start 而非 restart: 全新安装时服务未运行, restart 在部分 procd 状态会失败
killall video_downloader.py 2>/dev/null
/etc/init.d/videodownload enable >>"$LOG" 2>&1
/etc/init.d/videodownload start  >>"$LOG" 2>&1

# 5) 自检: 1 秒后进程没起来就补一次 restart, 并记录结果
sleep 1
ps | grep -q '[v]ideo_downloader.py' || /etc/init.d/videodownload restart >>"$LOG" 2>&1
if ps | grep -q '[v]ideo_downloader.py'; then
  echo "OK: videodownload backend running" >> "$LOG"
else
  echo "FAIL: videodownload backend NOT running, check: logread | grep video_downloader" >> "$LOG"
fi
echo "postinst done $(date)" >> "$LOG"
exit 0
EOF
chmod 755 "$WORK/pkg/DEBIAN/postinst"

# conffiles (官方规范: 升级保留用户配置; 每行绝对路径)
cat > "$WORK/pkg/DEBIAN/conffiles" << 'EOF'
/etc/config/videodownload
EOF
chmod 644 "$WORK/pkg/DEBIAN/conffiles"

# prerm
cat > "$WORK/pkg/DEBIAN/prerm" << 'EOF'
#!/bin/sh
[ -n "${IPKG_INSTROOT}" ] && exit 0
/etc/init.d/videodownload stop 2>/dev/null
/etc/init.d/videodownload disable 2>/dev/null
killall video_downloader.py 2>/dev/null || true
exit 0
EOF
chmod 755 "$WORK/pkg/DEBIAN/prerm"
echo "  ✅"

# ===== 5. 打 ipk =====
echo ""
echo "📦 打 ipk (路由器原生)..."

cd "$WORK"

# 强制 root:root owner
OWNER=0
GROUP=0

# ⚠️ 关键: OpenWrt 官方 ipkg-build 用的是「gzip 外层 + tar 容器」,
# 不是 ar! 以前用 ar rcs 打的包装不上(iStoreOS opkg 不认), 已按官方修正。
# 官方依据: SDK/scripts/ipkg-build 第195行:
#   tar -cf - ./debian-binary ./data.tar.gz ./control.tar.gz | gzip -n - > 包.ipk

# data.tar.gz
tar --owner=$OWNER --group=$GROUP --mtime=@0 -czf data.tar.gz -C "$WORK/pkg" usr etc

# control.tar.gz (conffiles/postinst/prerm 已在 DEBIAN 目录)
tar --owner=$OWNER --group=$GROUP --mtime=@0 -czf control.tar.gz -C "$WORK/pkg/DEBIAN" control conffiles postinst prerm

# debian-binary
printf '2.0\n' > debian-binary

# 官方格式打包: tar 容器 + gzip 外层 (顺序: debian-binary, data.tar.gz, control.tar.gz)
OUT_IPK="/tmp/${PKG_NAME}_${PKG_VER}_all.ipk"
rm -f "$OUT_IPK"
tar --format=gnu --sort=name -cf - --mtime=@0 ./debian-binary ./data.tar.gz ./control.tar.gz | gzip -n - > "$OUT_IPK"

echo "  ✅ $OUT_IPK"
ls -lh "$OUT_IPK"

# ===== 6. 验证 =====
echo ""
echo "🔍 验证..."
file "$OUT_IPK"; echo "包内成员:"; gzip -dc "$OUT_IPK" | tar -tf -
echo ""

# ===== 7. 可选: 直接安装 =====
echo ""
echo "=========================================="
echo "  ✅ IPK 打包完成!"
echo "=========================================="
echo ""
echo "📦 文件: $OUT_IPK"
echo ""
echo "现在安装? [y/N]"
read -t 10 answer 2>/dev/null || answer="n"

if [ "$answer" = "y" ] || [ "$answer" = "Y" ]; then
    echo ""
    echo "🚀 安装中..."
    opkg install "$OUT_IPK"
else
    echo ""
    echo "稍后手动安装:"
    echo "  opkg install $OUT_IPK"
fi

# 清理
rm -rf "$WORK"
echo ""
echo "搞定!"

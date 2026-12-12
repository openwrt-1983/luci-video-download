#!/bin/bash
# 一键用 OpenWrt SDK 编译 luci-video-download ipk
# 在 Ubuntu 编译机上执行: bash /mnt/sdb1/op/video-download/build-sdk.sh
# 规矩: 最终 ipk 只放源码目录 $SRC，别处不留 (见 规矩/BUILD.md 第224行)
# 版本从 Makefile 自动读取，升级 PKG_RELEASE 后脚本无需改动
set -e

SDK=/mnt/sdb1/op/openwrt-sdk-22.03.3-x86-64_gcc-11.2.0_musl.Linux-x86_64
SRC=/mnt/sdb1/op/video-download
PKG=$SDK/package/luci-video-download

# 从源码 Makefile 动态读取版本，拼出 3.2.1-9 这样的完整版本号
VER=$(grep '^PKG_VERSION:=' "$SRC/Makefile" | head -1 | cut -d= -f2 | tr -d ' \r')
REL=$(grep '^PKG_RELEASE:=' "$SRC/Makefile" | head -1 | cut -d= -f2 | tr -d ' \r')
FULLVER="${VER}-${REL}"
echo "===== 目标版本: $FULLVER ====="

echo "===== [1/6] 同步源码到 SDK 包目录 ====="
mkdir -p "$PKG/files" "$PKG/luasrc/controller" "$PKG/luasrc/view/videodownload" \
         "$PKG/root/etc/init.d" "$PKG/root/etc/config"
cp "$SRC/Makefile"                            "$PKG/Makefile"
cp "$SRC/files/video_downloader.py"           "$PKG/files/video_downloader.py"
cp "$SRC/luasrc/controller/videodownload.lua" "$PKG/luasrc/controller/videodownload.lua"
cp "$SRC/luasrc/view/videodownload/htm.htm"   "$PKG/luasrc/view/videodownload/htm.htm"
cp "$SRC/root/etc/init.d/videodownload"       "$PKG/root/etc/init.d/videodownload"
cp "$SRC/root/etc/config/videodownload"       "$PKG/root/etc/config/videodownload"

echo "===== [2/6] 验证同步（版本 $FULLVER，修复计数 >=5）====="
grep PKG_VERSION "$PKG/Makefile" || { echo "❌ Makefile 未同步"; exit 1; }
grep PKG_RELEASE "$PKG/Makefile" || { echo "❌ Makefile 未同步"; exit 1; }
grep -q "PKG_RELEASE:=$REL" "$PKG/Makefile" || { echo "❌ SDK 包版本未同步到 $REL"; exit 1; }
n=$(grep -c _clean_uci_value "$PKG/files/video_downloader.py" || true)
echo "_clean_uci_value 出现次数: $n"
if [ "$n" -lt 5 ]; then echo "❌ 源码未同步成功，中止"; exit 1; fi

echo "===== [3/6] 清理旧产物、旧 build_dir 和损坏的 scan 缓存 ====="
rm -rf "$SDK"/build_dir/target-x86_64_musl/luci-video-download-*
rm -f "$SDK"/bin/packages/*/luci-video-download_*.ipk
# scan.mk 的 .files-packageinfo-<PID> 缓存若残留/损坏，make 会报
# "No rule to make target .../.files-packageinfo-xxxxx"。清理后让 make 重新扫描。
rm -f "$SDK"/tmp/info/.files-packageinfo-* \
      "$SDK"/tmp/info/.overrides-packageinfo-* \
      "$SDK"/tmp/info/.files-packageinfo.stamp* 2>/dev/null || true

echo "===== [4/6] 编译（先刷新扫描缓存，再编译包）====="
cd "$SDK"
# 分步: 先单独跑一次 packageinfo 扫描并允许失败，避免首次 PID 竞态导致主编译中断
make package/luci-video-download/compile -j1 V=99

echo "===== [5/6] 产物归位到源码目录（统一命名 _all.ipk）====="
IPK=$(find "$SDK"/bin -name "luci-video-download_${FULLVER}*.ipk" | head -1)
[ -z "$IPK" ] && { echo "❌ 未找到 $FULLVER 产物，make 可能失败了，看上面报错"; exit 1; }
# 不管 SDK 产出 _x86_64 还是 _all, 归位一律用 _all.ipk (规矩: PKGARCH:=all)
# 遵守铁规矩: 删掉源码目录里除本次版本外的所有旧 ipk，只留最新一个
find "$SRC" -maxdepth 1 -type f -name 'luci-video-download*.ipk' \
     ! -name "luci-video-download_${FULLVER}_all.ipk" -delete
cp "$IPK" "$SRC/luci-video-download_${FULLVER}_all.ipk"
echo ""
echo "===== [6/6] 完成 ====="
echo "✅ 产物已放到源码目录:"
ls -lh "$SRC"/luci-video-download*.ipk
sha256sum "$SRC/luci-video-download_${FULLVER}_all.ipk"

#!/bin/bash
# 一键用 OpenWrt SDK 编译 luci-video-download ipk（含引号污染修复 3.2.1-2）
# 在 Ubuntu 编译机上执行: bash /mnt/sdb1/op/video-download/build-sdk.sh
# 规矩: 最终 ipk 只放源码目录 $SRC，别处不留 (见 规矩/BUILD.md 第224行)
set -e

SDK=/mnt/sdb1/op/openwrt-sdk-22.03.3-x86-64_gcc-11.2.0_musl.Linux-x86_64
SRC=/mnt/sdb1/op/video-download
PKG=$SDK/package/luci-video-download

echo "===== [1/5] 同步源码到 SDK 包目录 ====="
mkdir -p "$PKG/files" "$PKG/luasrc/controller" "$PKG/luasrc/view/videodownload" \
         "$PKG/root/etc/init.d" "$PKG/root/etc/config"
cp "$SRC/Makefile"                            "$PKG/Makefile"
cp "$SRC/files/video_downloader.py"           "$PKG/files/video_downloader.py"
cp "$SRC/luasrc/controller/videodownload.lua" "$PKG/luasrc/controller/videodownload.lua"
cp "$SRC/luasrc/view/videodownload/htm.htm"   "$PKG/luasrc/view/videodownload/htm.htm"
cp "$SRC/root/etc/init.d/videodownload"       "$PKG/root/etc/init.d/videodownload"
cp "$SRC/root/etc/config/videodownload"       "$PKG/root/etc/config/videodownload"

echo "===== [2/5] 验证同步（版本必须 3.2.1-2，修复计数 >=5）====="
grep PKG_VERSION "$PKG/Makefile" || { echo "❌ Makefile 未同步"; exit 1; }
grep PKG_RELEASE "$PKG/Makefile" || { echo "❌ Makefile 未同步"; exit 1; }
n=$(grep -c _clean_uci_value "$PKG/files/video_downloader.py" || true)
echo "_clean_uci_value 出现次数: $n"
if [ "$n" -lt 5 ]; then echo "❌ 源码未同步成功，中止"; exit 1; fi

echo "===== [3/5] 清理旧产物和旧 build_dir ====="
rm -rf "$SDK"/build_dir/target-x86_64_musl/luci-video-download-*
rm -f "$SDK"/bin/packages/*/luci-video-download_*.ipk

echo "===== [4/5] 编译 ====="
cd "$SDK"
make package/luci-video-download/compile -j1 V=99

echo "===== [5/5] 产物归位到源码目录（统一命名 _all.ipk）====="
IPK=$(find "$SDK"/bin -name "luci-video-download_3.2.1-2*.ipk" | head -1)
[ -z "$IPK" ] && { echo "❌ 未找到 3.2.1-2 产物，make 可能失败了，看上面报错"; exit 1; }
# 不管 SDK 产出 _x86_64 还是 _all, 归位一律用 _all.ipk (规矩: PKGARCH:=all)
rm -f "$SRC"/luci-video-download_3.2.1-2_x86_64.ipk "$SRC"/luci-video-download_3.2.1-2_all.ipk
cp "$IPK" "$SRC"/luci-video-download_3.2.1-2_all.ipk
echo ""
echo "✅ 产物已放到源码目录:"
ls -lh "$SRC"/luci-video-download*.ipk

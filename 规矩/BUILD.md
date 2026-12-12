# OpenWrt SDK 编译 ipk 记录

## 为什么要 SDK？

**手动打 ipk 永远是 Malformed**。不管用什么 Python tarfile、GNU ar、dpkg-deb，路由器的 busybox-opkg 就是不认。

只有 **OpenWrt SDK 官方的 `ipkg-build` 脚本**打出来的 ipk 才能装。

---

## 本次环境

| | |
|--|--|
| 宿主机 | Ubuntu (x86_64) |
| SDK | OpenWrt 22.03.3 x86_64 |
| SDK 文件 | `openwrt-sdk-22.03.3-x86-64_gcc-11.2.0_musl.Linux-x86_64.tar.xz` |
| SDK 大小 | 159MB |
| 路由器 | iStoreOS22 (x86_64) |
| 路由器 opkg | busybox-opkg |

---

## SDK 下载地址

```
https://downloads.openwrt.org/releases/22.03.3/targets/x86/64/openwrt-sdk-22.03.3-x86-64_gcc-11.2.0_musl.Linux-x86_64.tar.xz
```

SHA256: `9d1baedaa5af889b545f3d372a015c0b117424d5696222fb9de95ad69c33442b`

国内镜像可能 403/404，直接走 downloads.openwrt.org 就行（速度约 550KB/s）。

---

## 完整编译步骤

```bash
# ===== 1. 下载 SDK =====
cd /mnt/sdb1/op
wget https://downloads.openwrt.org/releases/22.03.3/targets/x86/64/openwrt-sdk-22.03.3-x86-64_gcc-11.2.0_musl.Linux-x86_64.tar.xz

# ===== 2. 解压 =====
tar xJf openwrt-sdk-22.03.3-x86-64_gcc-11.2.0_musl.Linux-x86_64.tar.xz

# ===== 3. 把包放进 SDK =====
SDK_DIR=openwrt-sdk-22.03.3-x86-64_gcc-11.2.0_musl.Linux-x86_64
PKG_DIR=$SDK_DIR/package/luci-video-download
SRC=/mnt/sdb1/op/video-download

mkdir -p "$PKG_DIR/files" "$PKG_DIR/luasrc/controller" \
         "$PKG_DIR/luasrc/view/videodownload" \
         "$PKG_DIR/root/etc/init.d" "$PKG_DIR/root/etc/config"

cp "$SRC/Makefile"                             "$PKG_DIR/"
cp "$SRC/files/video_downloader.py"            "$PKG_DIR/files/"
cp "$SRC/luasrc/controller/videodownload.lua"  "$PKG_DIR/luasrc/controller/"
cp "$SRC/luasrc/view/videodownload/htm.htm"    "$PKG_DIR/luasrc/view/videodownload/"
cp "$SRC/root/etc/init.d/videodownload"        "$PKG_DIR/root/etc/init.d/"
cp "$SRC/root/etc/config/videodownload"        "$PKG_DIR/root/etc/config/"

# ===== 4. 配置 SDK =====
cd "$SDK_DIR"
make defconfig

# ===== 5. 编译 =====
make package/luci-video-download/compile V=s

# ===== 6. 找产物 =====
find bin -name "luci-video-download*.ipk"
# 产物路径: bin/packages/x86_64/base/luci-video-download_3.2.0-1_x86_64.ipk
```

---

## SDK Makefile 写法（关键）

```makefile
include $(TOPDIR)/rules.mk

PKG_NAME:=luci-video-download
PKG_VERSION:=3.2.0
PKG_RELEASE:=1

PKG_MAINTAINER:=openwrt-1983
PKG_LICENSE:=MIT

include $(INCLUDE_DIR)/package.mk

define Package/luci-video-download
  SECTION:=luci
  CATEGORY:=LuCI
  SUBMENU:=Applications
  TITLE:=OpenWrt Video Downloader
  DEPENDS:=+python3-light +python3-urllib +ffmpeg +luci-base
endef

define Package/luci-video-download/description
  Multi-source video downloader with LUCI web interface.
  FFmpeg auto m3u8 decrypt and merge to MP4. TVBox subscription import.
endef

define Build/Prepare
	$(call Build/Prepare/Default)
endef

define Build/Compile
	:
endef

define Package/luci-video-download/install
	$(INSTALL_DIR) $(1)/usr/bin
	$(INSTALL_BIN) ./files/video_downloader.py $(1)/usr/bin/
	$(INSTALL_DIR) $(1)/etc/init.d
	$(INSTALL_BIN) ./root/etc/init.d/videodownload $(1)/etc/init.d/
	$(INSTALL_DIR) $(1)/etc/config
	$(INSTALL_CONF) ./root/etc/config/videodownload $(1)/etc/config/
	$(INSTALL_DIR) $(1)/usr/lib/lua/luci/controller
	$(INSTALL_DATA) ./luasrc/controller/videodownload.lua $(1)/usr/lib/lua/luci/controller/
	$(INSTALL_DIR) $(1)/usr/lib/lua/luci/view/videodownload
	$(INSTALL_DATA) ./luasrc/view/videodownload/htm.htm $(1)/usr/lib/lua/luci/view/videodownload/
endef

define Package/luci-video-download/postinst
#!/bin/sh
[ ! -d /mnt/sdb1/downloads ] && mkdir -p /mnt/sdb1/downloads
/etc/init.d/videodownload enable 2>/dev/null
/etc/init.d/videodownload start 2>/dev/null
exit 0
endef

define Package/luci-video-download/prerm
#!/bin/sh
/etc/init.d/videodownload stop 2>/dev/null
/etc/init.d/videodownload disable 2>/dev/null
killall video_downloader.py 2>/dev/null || true
exit 0
endef

$(eval $(call BuildPackage,luci-video-download))
```

---

## SDK 产物格式 vs 手动打包格式

| | SDK ipkg-build | 我们手动打的 |
|--|----------------|-------------|
| 外层格式 | **gzip 压缩** | ar (Debian 2.0) |
| 解压后 | debian-binary + control.tar.gz + data.tar.gz | 同左 |
| tar 压缩 | gz | xz |
| 架构 | x86_64 | all |
| postinst | SDK 自动生成 `default_postinst` | 我们的脚本 |
| 路由器能装？ | ✅ | ❌ |

**关键：OpenWrt ipk 是 gzip 包，不是 Debian ar 包！**

`file` 命令看 SDK 产物：
```
luci-video-download_3.2.0-1_x86_64.ipk: gzip compressed data, from Unix
```

而手动打的：
```
luci-video-download_3.2.0-1_all.ipk: Debian binary package (format 2.0)
```

**opkg 要的是前者！** 它会 gunzip → tar xzf → 然后读里面的 control。

---

## SDK ipkg-build 做了什么

SDK 的 `scripts/ipkg-build` 脚本：
1. 用 `fakeroot` 跑，确保 root:root
2. 调 `$(TAR)` 打 control.tar.gz 和 data.tar.gz
3. 加 debian-binary（2.0\n）
4. **最后用 gzip 压缩整个 ipk** ← 这步是关键！

如果要手动模拟 SDK 格式：
```bash
# 先打里面
tar --owner=0 --group=0 --mtime=@0 -czf control.tar.gz -C pkg/DEBIAN control postinst prerm
tar --owner=0 --group=0 --mtime=@0 -czf data.tar.gz -C pkg usr etc
printf '2.0\n' > debian-binary

# 然后拼成一个 tar
tar --owner=0 --group=0 -cf inner.tar debian-binary control.tar.gz data.tar.gz

# 最后外层 gzip
gzip -c inner.tar > luci-video-download_3.2.0-1_x86_64.ipk
```

但**直接用 SDK 的 ipkg-build 才是最靠谱的**，不要自己造轮子。

---

## 路由器安装

```bash
opkg update
opkg install python3-light python3-uuid python3-urllib ffmpeg luci-base

wget https://github.com/openwrt-1983/luci-video-download/releases/download/v3.2.0/luci-video-download_3.2.0-1_x86_64.ipk -O /tmp/lvd.ipk
opkg install /tmp/lvd.ipk
```

---

## 下次重复编译

```bash
SDK_DIR=/mnt/sdb1/op/openwrt-sdk-22.03.3-x86-64_gcc-11.2.0_musl.Linux-x86_64

# 清理旧产物
rm -f "$SDK_DIR"/bin/packages/x86_64/base/luci-video-download_*.ipk
rm -rf "$SDK_DIR"/build_dir/target-x86_64_musl/luci-video-download-*

# 重新编译
cd "$SDK_DIR"
make package/luci-video-download/compile V=s

# 拷贝产物
cp bin/packages/x86_64/base/luci-video-download_3.2.0-1_x86_64.ipk /mnt/sdb1/op/video-download/
```

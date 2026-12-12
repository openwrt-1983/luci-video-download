#
# Copyright (C) 2026 openwrt-1983
#
# This is free software, licensed under the MIT License.
#

include $(TOPDIR)/rules.mk

PKG_NAME:=luci-video-download
PKG_VERSION:=3.2.1
PKG_RELEASE:=2

PKG_MAINTAINER:=openwrt-1983
PKG_LICENSE:=MIT
PKGARCH:=all

include $(INCLUDE_DIR)/package.mk

define Package/luci-video-download
  SECTION:=luci
  CATEGORY:=LuCI
  SUBMENU:=Applications
  TITLE:=OpenWrt Video Downloader
  URL:=https://github.com/openwrt-1983/luci-video-download
  DEPENDS:=+python3-light +python3-urllib +ffmpeg +luci-base
endef

define Package/luci-video-download/description
  Multi-source video downloader with LUCI web interface.
  FFmpeg auto m3u8 decrypt and merge to MP4.
  TVBox subscription import.
  Download to NAS/USB, playback on TV via LAN share.
endef

# 纯脚本包: 必须有这两段, 否则 SDK 用默认 Build/Compile,
# 会去 build_dir 找不存在的 Makefile → "No targets specified and no makefile found"
define Build/Prepare
	$(call Build/Prepare/Default)
endef

define Build/Compile
	:
endef

# 配置文件: 升级时保留用户修改 (官方规范: 每行一个, 列表不缩进)
define Package/luci-video-download/conffiles
/etc/config/videodownload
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
# 镜像构建期(host)不执行, 只在真机安装后执行
[ -n "$${IPKG_INSTROOT}" ] && exit 0
[ ! -d /mnt/sdc1/downloads ] && mkdir -p /mnt/sdc1/downloads
# 关键: LuCI 把 controller 编译缓存放 /tmp/luci-*cache, 不清理则 uhttpd 继续用旧菜单索引,
# 表现为"装了新包但服务菜单里找不到入口"。必须先清缓存并重启 uhttpd。
rm -rf /tmp/luci-modulecache /tmp/luci-templatecache /tmp/luci-indexcache* 2>/dev/null
/etc/init.d/uhttpd restart >/dev/null 2>&1
/etc/init.d/videodownload enable 2>/dev/null
# 升级安装: 必须 restart 才能真正加载新代码 (start 对已在跑的旧进程无效)
# 首次安装: restart 可能失败, 用 || start 兜底
/etc/init.d/videodownload restart 2>/dev/null || /etc/init.d/videodownload start 2>/dev/null
exit 0
endef

define Package/luci-video-download/prerm
#!/bin/sh
[ -n "$${IPKG_INSTROOT}" ] && exit 0
/etc/init.d/videodownload stop 2>/dev/null
/etc/init.d/videodownload disable 2>/dev/null
killall video_downloader.py 2>/dev/null || true
exit 0
endef

$(eval $(call BuildPackage,luci-video-download))

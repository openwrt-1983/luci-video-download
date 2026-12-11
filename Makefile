#
# Copyright (C) 2026 openwrt-1983
#
# This is free software, licensed under the GNU General Public License v3.
#

include $(TOPDIR)/rules.mk

PKG_NAME:=luci-video-download
PKG_VERSION:=3.2.1
PKG_RELEASE:=1

PKG_MAINTAINER:=openwrt-1983
PKG_LICENSE:=MIT

include $(INCLUDE_DIR)/package.mk

define Package/luci-video-download
  SECTION:=luci
  CATEGORY:=LuCI
  SUBMENU:=Applications
  TITLE:=OpenWrt Video Downloader
  DEPENDS:=+python3-light +python3-urllib +python3-uuid +python3-json +ffmpeg +luci-base
endef

define Package/luci-video-download/description
  Multi-source video downloader with LUCI web interface.
  FFmpeg auto m3u8 decrypt and merge to MP4.
  TVBox subscription import.
  Download to NAS/USB, playback on TV via LAN share.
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

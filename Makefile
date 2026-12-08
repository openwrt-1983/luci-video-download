#
# OpenWrt Video Downloader v3.1
# 极简依赖: python3 (必须) + ffmpeg (可选，加密HLS需要)
#

include $(TOPDIR)/rules.mk

PKG_NAME:=videodownload
PKG_VERSION:=3.1.0
PKG_RELEASE:=1

PKG_MAINTAINER:=Video Downloader
PKG_LICENSE:=MIT

include $(INCLUDE_DIR)/package.mk

define Package/videodownload
  SECTION:=utils
  CATEGORY:=Utilities
  TITLE:=OpenWrt Video Downloader (极简版)
  DESCRIPTION:=\
    极简影视下载工具，只为下载而生。\n\
    - Python 纯代码下载 (无需额外依赖)\n\
    - FFmpeg 可选: 有则自动解密+HLS合并成MP4\n\
    - 无加密HLS: 直接下载合并成.ts\n\
    - 多源聚合搜索，支持TVBox订阅导入\n\
    - LUCI Web界面，批量下载整部剧\n\
    - 下载完成局域网共享给电视播放
  DEPENDS:=+python3-light +python3-urllib +ffmpeg +luci
endef

define Package/videodownload/description
  Minimal video downloader for OpenWrt.
  Core deps: python3 (required).
  Optional: ffmpeg (for encrypted HLS/m3u8 auto decrypt + merge to MP4).
  Plain Python works for all unencrypted HLS and direct links.
endef

define Build/Prepare
	:
endef

define Build/Compile
	:
endef

define Package/videodownload/install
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

define Package/videodownload/postinst
#!/bin/sh
DEFAULT_PATH="/mnt/sdb1/downloads"
[ ! -d "$DEFAULT_PATH" ] && mkdir -p "$DEFAULT_PATH"
/etc/init.d/videodownload enable 2>/dev/null
/etc/init.d/videodownload start 2>/dev/null
echo "Video Downloader v3.1 installed!"
echo "Core: python3. Optional: ffmpeg for encrypted HLS."
echo "Access: LUCI -> Services -> 影视下载"
endef

define Package/videodownload/prerm
#!/bin/sh
/etc/init.d/videodownload stop 2>/dev/null
/etc/init.d/videodownload disable 2>/dev/null
endef

$(eval $(call BuildPackage,videodownload))

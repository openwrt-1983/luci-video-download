#
# OpenWrt luci-video-download v3.2.0
# 包名: luci-video-download (ipk文件名由此决定)
# 内部 UCI/init.d/LUCI 路径保持 videodownload 以兼容升级
#

include $(TOPDIR)/rules.mk

PKG_NAME:=luci-video-download
PKG_VERSION:=3.2.0
PKG_RELEASE:=1

PKG_MAINTAINER:=openwrt-1983
PKG_LICENSE:=MIT

include $(INCLUDE_DIR)/package.mk

define Package/luci-video-download
  SECTION:=utils
  CATEGORY:=Utilities
  TITLE:=OpenWrt Video Downloader
  DESCRIPTION:=\
    多源聚合影视下载工具。\n\
    - 多源并发搜索 (最多99个源)\n\
    - TVBox 订阅一键导入\n\
    - FFmpeg 全自动 m3u8 解密+下载+合并成MP4\n\
    - LUCI Web界面, 批量下载整部剧\n\
    - 下载到局域网共享给电视播放
  DEPENDS:=+python3-light +python3-urllib +ffmpeg +luci
endef

define Package/luci-video-download/description
  Multi-source video downloader for OpenWrt.
  FFmpeg auto decrypt + merge HLS/m3u8 to MP4.
  LUCI web interface, supports TVBox subscription import.
endef

define Build/Prepare
	:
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
DEFAULT_PATH="/mnt/sdb1/downloads"
[ ! -d "$DEFAULT_PATH" ] && mkdir -p "$DEFAULT_PATH"
/etc/init.d/videodownload enable 2>/dev/null
/etc/init.d/videodownload start 2>/dev/null
echo "luci-video-download v3.2.0 installed!"
echo "Access: LUCI -> Services -> 影视下载"
endef

define Package/luci-video-download/prerm
#!/bin/sh
/etc/init.d/videodownload stop 2>/dev/null
/etc/init.d/videodownload disable 2>/dev/null
endef

$(eval $(call BuildPackage,luci-video-download))

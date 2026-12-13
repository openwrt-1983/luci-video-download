#
# Copyright (C) 2026 openwrt-1983
#
# This is free software, licensed under the MIT License.
#

include $(TOPDIR)/rules.mk

PKG_NAME:=luci-video-download
PKG_VERSION:=3.2.1
PKG_RELEASE:=30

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

	# sysupgrade.conf 详细说明文档: 随包装到运行数据目录, 用户可 cat 直接查看。
	# 只新增这一个文件, 不触碰目录里任何已有运行数据(源列表/任务/封面)。
	$(INSTALL_DIR) $(1)/usr/videodownload
	$(INSTALL_DATA) ./files/SYSUPGRADE-README.txt $(1)/usr/videodownload/

	# 刷机备份清单: 放 OpenWrt 官方的 /lib/upgrade/keep.d/, 完全不碰 /etc/sysupgrade.conf。
	# 里面含中文说明注释, 用户 cat 即可看懂这个文件的作用。
	$(INSTALL_DIR) $(1)/lib/upgrade/keep.d
	$(INSTALL_DATA) ./files/keep.d-luci-video-download $(1)/lib/upgrade/keep.d/luci-video-download
endef

# 安装前只停进程, 绝不删除 /usr/videodownload 里的任何运行数据。
# 阿龙明确要求: 源列表/任务/封面缓存/搜索历史/版本文件 重装升级后原样保留。
# 注意: 这里必须和 ipk-control/preinst 保持一致 —— SDK 编译会走本段定义,
# 手动重打包会走 ipk-control/, 两条路径行为必须完全相同, 否则 SDK 包又会清源。
define Package/luci-video-download/preinst
#!/bin/sh
[ -n "$${IPKG_INSTROOT}" ] && exit 0
# 只杀进程, 防止旧线程回写; 不删任何数据。
killall video_downloader.py 2>/dev/null || true
# 刷机备份清单改由 /lib/upgrade/keep.d/luci-video-download 提供(随包装),
# 这里完全不碰 /etc/sysupgrade.conf, 那个文件保持系统原样。
# 清 LuCI 缓存, 避免装完菜单/视图还用旧索引
rm -rf /tmp/luci-modulecache /tmp/luci-templatecache /tmp/luci-indexcache* 2>/dev/null
exit 0
endef

define Package/luci-video-download/postinst
#!/bin/sh
# 镜像构建期(host)不执行, 只在真机安装后执行
[ -n "$${IPKG_INSTROOT}" ] && exit 0
[ ! -d /mnt/sdc1/downloads ] && mkdir -p /mnt/sdc1/downloads
# version.txt 只在首次安装(文件不存在)时写一次; 升级保留原文件, 后端从 opkg 记录读真实版本。
mkdir -p /usr/videodownload
[ -f /usr/videodownload/version.txt ] || echo '3.2.1-30' > /usr/videodownload/version.txt
# 刷机备份清单在 /lib/upgrade/keep.d/luci-video-download(随包装); 不碰 /etc/sysupgrade.conf。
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

# 卸载(remove)也绝不删运行数据: 阿龙明确要求源列表/任务/封面/版本文件一律保留,
# 连卸载都留着 —— 这样万一误卸载再装回, 源和任务还在。
# 只杀进程 + 清 LuCI 缓存; sysupgrade.conf 备份条目也保留, 刷机仍能恢复。
# 必须与 ipk-control/postrm 保持一致。
define Package/luci-video-download/postrm
#!/bin/sh
[ -n "$${IPKG_INSTROOT}" ] && exit 0
# 真正卸载时才停进程; 升级(opkg 带 1)不进来。
[ "$$1" = "remove" ] || exit 0
killall video_downloader.py 2>/dev/null || true
# 不删 /usr/videodownload, 不删 .vdcache, 不删 sysupgrade.conf 条目。
# 只清 LuCI 缓存, 让菜单/视图立即失效。
rm -rf /tmp/luci-modulecache /tmp/luci-templatecache /tmp/luci-indexcache* 2>/dev/null
exit 0
endef

$(eval $(call BuildPackage,luci-video-download))

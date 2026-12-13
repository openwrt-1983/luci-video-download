#
# Copyright (C) 2026 openwrt-1983
#
# This is free software, licensed under the MIT License.
#

include $(TOPDIR)/rules.mk

PKG_NAME:=luci-video-download
PKG_VERSION:=3.2.1
PKG_RELEASE:=29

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
# sysupgrade 备份条目: 确保存在(幂等), 保护刷机后源列表不丢。
# 详细中文说明写进 sysupgrade.conf 文件本身(全是 # 注释, 不影响系统读取), 只写一次。
if ! grep -q 'videodownload 说明开始' /etc/sysupgrade.conf 2>/dev/null; then
cat >> /etc/sysupgrade.conf <<'VDNOTE'
# ==== videodownload 说明开始（下面全是注释，不影响系统，可放心看）====
#
# 【一、这个文件是干嘛的】
# /etc/sysupgrade.conf 是 OpenWrt 系统自带的“刷机备份清单”。
# 你给路由器刷固件（升级/刷机）时，系统会照着这个清单，把里面列出的
# 文件或文件夹先打包保存，刷完新系统再自动还原回去。
# 一句话：写进这个文件的路径，刷机后还在；没写的，刷机后就没了。
#
# 【二、怎么看这个文件】
# 以 # 开头的行是注释，写给人看的说明，系统不处理，写中文没问题。
# 顶格写、不以 # 开头的行，才是系统真正要备份的路径。
# 比如这一行（前面没有 #）：/usr/videodownload 就是一条真正生效的备份路径。
#
# 【三、开头那几行英文是什么意思】
#   ## This file contains files and directories that should be preserved during an upgrade.
#   翻译：这个文件用来记录“升级时应当保留”的文件和目录。
#   # /etc/example.conf      # /etc/openvpn/
#   这两行是系统给的示例，前面有 #，不生效，只是告诉你“路径要这样写”。
#
# 【四、为什么有 /usr/videodownload 这一行】
# 这是 videodownload（影视下载）插件写的。插件把你添加的源、下载任务、
# 封面缓存、搜索历史、日志都放在 /usr/videodownload 文件夹里。
# 把它列进备份清单后，下次刷机这些都会自动带回去，不用重新添加。
# ★ 这一行千万别删！删了刷机后源和任务就全丢了，插件会退回 7 个默认源。
#
# 【五、“装完又变回 7 个源”是怎么回事】
# 7 个正好是插件内置的默认源数量，变回 7 个说明源列表文件被删了。
# 这不是本文件的错，是旧版本安装脚本残留的清理命令（rm -rf）把
# /usr/videodownload 删掉了。从 v3.2.1-27 起已彻底修掉，
# 现在安装、升级、卸载都不会再动这个文件夹。
#
# 【六、下载的电影会不会被备份】
# 不会。成片放在 /mnt/sdc1/downloads，不在备份清单里，刷机也不动它，
# 因为视频文件太大，不适合塞进系统备份。
#
# 【七、常用命令（可直接复制，都是只查看、不刷机）】
#   cat /etc/sysupgrade.conf                            查看本文件
#   sysupgrade -l | grep videodownload                 列出刷机会保留哪些文件
#   sysupgrade -b /tmp/check.tar.gz                     生成备份包检查一下
#   echo '/usr/videodownload' >> /etc/sysupgrade.conf   这一行没了就手动补回
#
# 【八、更详细的说明】
# 装了插件后 SSH 执行：cat /usr/videodownload/SYSUPGRADE-README.txt
# 那份文档把原理、刷机步骤、常见问题都写全了。
#
# ==== videodownload 说明结束 ====
VDNOTE
fi
grep -q '^/usr/videodownload$$' /etc/sysupgrade.conf 2>/dev/null || echo '/usr/videodownload' >> /etc/sysupgrade.conf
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
[ -f /usr/videodownload/version.txt ] || echo '3.2.1-29' > /usr/videodownload/version.txt
# sysupgrade.conf: 把详细中文说明写进文件本身(全是 # 注释, 不影响系统读取), 幂等只写一次。
if ! grep -q 'videodownload 说明开始' /etc/sysupgrade.conf 2>/dev/null; then
cat >> /etc/sysupgrade.conf <<'VDNOTE'
# ==== videodownload 说明开始（下面全是注释，不影响系统，可放心看）====
#
# 【一、这个文件是干嘛的】
# /etc/sysupgrade.conf 是 OpenWrt 系统自带的“刷机备份清单”。
# 你给路由器刷固件（升级/刷机）时，系统会照着这个清单，把里面列出的
# 文件或文件夹先打包保存，刷完新系统再自动还原回去。
# 一句话：写进这个文件的路径，刷机后还在；没写的，刷机后就没了。
#
# 【二、怎么看这个文件】
# 以 # 开头的行是注释，写给人看的说明，系统不处理，写中文没问题。
# 顶格写、不以 # 开头的行，才是系统真正要备份的路径。
# 比如这一行（前面没有 #）：/usr/videodownload 就是一条真正生效的备份路径。
#
# 【三、开头那几行英文是什么意思】
#   ## This file contains files and directories that should be preserved during an upgrade.
#   翻译：这个文件用来记录“升级时应当保留”的文件和目录。
#   # /etc/example.conf      # /etc/openvpn/
#   这两行是系统给的示例，前面有 #，不生效，只是告诉你“路径要这样写”。
#
# 【四、为什么有 /usr/videodownload 这一行】
# 这是 videodownload（影视下载）插件写的。插件把你添加的源、下载任务、
# 封面缓存、搜索历史、日志都放在 /usr/videodownload 文件夹里。
# 把它列进备份清单后，下次刷机这些都会自动带回去，不用重新添加。
# ★ 这一行千万别删！删了刷机后源和任务就全丢了，插件会退回 7 个默认源。
#
# 【五、“装完又变回 7 个源”是怎么回事】
# 7 个正好是插件内置的默认源数量，变回 7 个说明源列表文件被删了。
# 这不是本文件的错，是旧版本安装脚本残留的清理命令（rm -rf）把
# /usr/videodownload 删掉了。从 v3.2.1-27 起已彻底修掉，
# 现在安装、升级、卸载都不会再动这个文件夹。
#
# 【六、下载的电影会不会被备份】
# 不会。成片放在 /mnt/sdc1/downloads，不在备份清单里，刷机也不动它，
# 因为视频文件太大，不适合塞进系统备份。
#
# 【七、常用命令（可直接复制，都是只查看、不刷机）】
#   cat /etc/sysupgrade.conf                            查看本文件
#   sysupgrade -l | grep videodownload                 列出刷机会保留哪些文件
#   sysupgrade -b /tmp/check.tar.gz                     生成备份包检查一下
#   echo '/usr/videodownload' >> /etc/sysupgrade.conf   这一行没了就手动补回
#
# 【八、更详细的说明】
# 装了插件后 SSH 执行：cat /usr/videodownload/SYSUPGRADE-README.txt
# 那份文档把原理、刷机步骤、常见问题都写全了。
#
# ==== videodownload 说明结束 ====
VDNOTE
fi
# 幂等确保 sysupgrade 备份条目存在（已含就不重复写，不删任何东西）。
grep -q '^/usr/videodownload$$' /etc/sysupgrade.conf 2>/dev/null || echo '/usr/videodownload' >> /etc/sysupgrade.conf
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

# OpenWrt 官方规范摘录与合规审查

> 目的：把官方规范要点 + 链接长期留存，避免凭经验臆测（如曾误造 `python3-json` 包）。
> 查证日期：2026-12-11。openwrt.org 正文被 Anubis 反爬拦截，采用官方 `?rev=` 快照 + 官方 GitHub raw 示例 + 多源搜索交叉验证。

## 一、官方资料来源（链接）

| 主题 | 官方链接 | 获取方式 |
|---|---|---|
| Creating packages（Makefile 变量/块） | https://openwrt.org/docs/guide-developer/packages | `?rev=1637101516` 快照可读 |
| Using Dependencies（DEPENDS 语法） | https://openwrt.org/docs/guide-developer/dependencies | WebSearch 快照可读 |
| Procd Init Scripts | https://openwrt.org/docs/guide-developer/procd-init-scripts | `?s` 快照可读 |
| Init Scripts（enable/disable、IPKG_INSTROOT） | https://openwrt.org/docs/techref/initscripts | WebSearch 快照可读 |
| Python 拆包说明 | https://openwrt.org/docs/guide-user/services/python | WebSearch 快照可读 |
| python3-uuid 是独立包 | https://openwrt.org/packages/pkgdata/python3-uuid | WebSearch 结果可读 |
| LuCI app Makefile 真实示例 | https://raw.githubusercontent.com/openwrt/luci/master/applications/luci-app-aria2/Makefile | GitHub raw 直读 ✅ |
| OpenWrt 构建系统 package/Makefile | https://raw.githubusercontent.com/openwrt/openwrt/master/package/Makefile | GitHub raw 直读 ✅ |
| LuCI 技术参考 | https://openwrt.org/docs/techref/luci | WebSearch 快照可读 |

> 备注：`PKGARCH:=all` / `Package/conffiles` 缩进规则 / postinst 的 `!` 细节，来自 `packages?rev=1551689511` 与 `packages?rev=1637101516` 两份官方快照，内容一致，交叉确认。

## 二、官方规范要点（逐条）

### 1. Package Makefile 变量（`define Package/xxx` 内）
官方原文（packages 文档）：
- `SECTION` - The type of package (currently unused)
- `CATEGORY` - Which menu it appears in menuconfig
- `TITLE` - A short description of the package
- `URL` - Where to find the original software（新包建议提供）
- `MAINTAINER` - (required for new packages) Who to contact
- `DESCRIPTION` - (deprecated) A long description → **改用 `Package/xxx/description`**
- `DEPENDS` - Which packages must be built/installed before this package
- `EXTRA_DEPENDS` - (optional) Runtime dependencies, don't get built, only added to package control file
- `PKGARCH` - optional. Set to `all` to produce `Architecture: all`.

### 2. PKGARCH:=all（本项目的关键项）
官方原文：
> By default, packages are built for the target architecture ... if a package only contains **scripts or resources**, marking it with `PKGARCH:=all` will make a **single ipk file that can be installed on any target architecture**.

结论：本项目全是 .py/.lua/.sh 脚本，无编译二进制 → **必须设 `PKGARCH:=all`**，否则只能装 x86_64。

### 3. Build/Compile
官方原文：
> `Build/Compile` (optional): How to compile the source; in most cases you should **leave this undefined**, because then the default is used ...

结论：纯脚本包应省略 `Build/Compile` 和 `Build/Prepare`，不要写无意义的 `:` 或 `$(call Build/Prepare/Default)`（那两行只在有源码需编译时有意义）。

### 4. Package/conffiles
官方原文：
> `Package/conffiles` (optional): A list of config files installed by this package, one file per line.
> **The file list section should not be indented: no leading tabs or spaces in the section.**

结论：只有 UCI 主配置 `/etc/config/videodownload` 声明为 conffiles（升级时保留用户配置），且**列表行不能缩进**。
源列表 `videodownload_sources.json` 不是 UCI 配置，按阿龙定下的归置放在 `/usr/videodownload`，通过 `/etc/sysupgrade.conf` 备份恢复，不再声明为 conffiles。

### 5. postinst / prerm（脚本正文块）
官方原文：
> `Package/postinst`: the actual text of the script executed after installation. **Don't forget to include `#!/bin/sh`.**
> `Package/prerm` / `postrm`: same + if need abort, have the script return false.
> Alternatively use an **uci-default script** executed automatically on runtime installs.

关键警告（Init Scripts 文档）：
> OpenWrt initscripts will be run **while building OpenWrt images** (when installing packages into ROM image) on the **host system**. When being run by the build system, env var **`${IPKG_INSTROOT}`** will be set to the working dir. On target system it's empty/unset.

结论：postinst 里 `enable`/`start` 必须判空 `IPKG_INSTROOT`，否则编译镜像时会在构建主机上误启动服务。

### 6. DEPENDS 语法（dependencies 文档）
- `+package`：选中本包时**自动选中**该依赖（装机时 opkg 自动装）→ 本项目所有依赖都用 `+`，正确。
- `package`（无前缀）：只依赖不自动选。
- `@SYMBOL`：配置符号条件，opkg 安装时**不检查**。
- 警告官方原话：不要把 `@` 与安装期依赖混用——"the resulting ipkg depends on the unresolvable BUSYBOX_CONFIG_x, so your package cannot be installed later on a box with opkg"。
- LuCI 官方 app 示例（`luci-app-aria2/Makefile`）：`LUCI_DEPENDS:=+luci-base +aria2` → 证实 `+luci-base` 写法正确。

### 7. procd init 脚本（procd-init-scripts 文档）
官方示例：
```
#!/bin/sh /etc/rc.common
START=90
STOP=01
USE_PROCD=1
start_service() {
    procd_open_instance
    procd_set_param command /bin/sh "..."   # 服务必须前台运行
    procd_set_param respawn ${threshold:-3600} ${timeout:-5} ${retry:-5}
    procd_set_param stdout 1
    procd_close_instance
}
```
- 服务进程**必须前台运行**（本项目的 Python HTTPServer `serve_forever()` 就是前台，合规）。
- `USE_PROCD=1` ✅；`procd_set_param respawn/stdout/stderr` ✅。
- `service_triggers()` 用 `procd_add_reload_trigger "videodownload"` ✅。

### 8. Python 模块拆包（本项目踩坑根源）
- `python3-light` 是精简包，**不含 uuid、urllib** 等拆出去的模块。
- `uuid` 独立包：`python3-uuid`（依赖 python3-light + libuuid1）✅ 必须声明。
- **`json` 是核心模块，随 python3-light 自带，没有 python3-json 包**（软件源里 `python3-jsonpath-ng`/`python3-jsonschema` 是第三方库，不是它）。曾误加导致 opkg 报错，已从全部依赖中剔除。

## 三、本项目合规审查（2026-12-11）

| # | 文件 | 不规范处 | 官方依据 | 处理 |
|---|---|---|---|---|
| 1 | Makefile | 缺 `PKGARCH:=all`，纯脚本包却是 x86_64 专属 | packages: PKGARCH | 加 `PKGARCH:=all` |
| 2 | Makefile | 缺 `URL` | packages: URL/MAINTAINER | 加 URL |
| 3 | Makefile | 头部注释 GPL v3 与 `PKG_LICENSE:=MIT` 矛盾 | — | 改注释为 MIT |
| 4 | Makefile | `Build/Prepare`/`Build/Compile` 多余 | packages: 多数情况 leave undefined | 删除 |
| 5 | Makefile | 配置文件未声明 conffiles | packages: Package/conffiles | 加 conffiles（不缩进，仅 `/etc/config/videodownload`） |
| 6 | Makefile | postinst/prerm 未判 `${IPKG_INSTROOT}` | initscripts: host 构建警告 | 加判空守卫 |
| 7 | init.d | `which` 硬编码 `/usr/bin/which`；提示语残留 `python3-json` | 通用规范 | 用 `command -v`，改提示语 |
| 8 | init.d | `procd_set_param respawn` 裸用 | procd-init-scripts 示例带阈值 | 补阈值参数 |
| 9 | build-ipk-on-router.sh | control 写 `Architecture: all` ✅ 但缺 `conffiles` 生成、postinst/prerm 无 IPKG_INSTROOT | 同上 | 同步补齐 |
| 10 | luasrc/controller | `module(..., package.seeall)` 是旧写法，且顶层 `start_service/stop_service` 与 init 函数同名 | LuCI 新规范推荐 local module | 属风格项，暂不改（不影响功能） |
| 11 | 路径归置 | 曾考虑把可执行脚本和 LuCI controller/view 搬进 `/usr/videodownload` 并用软链接回 | OpenWrt/LuCI 标准安装路径 | 撤回：`/etc/config`、`/etc/init.d`、`/usr/bin/*.py`、`/usr/lib/lua/luci/...` 全部保持官方标准位置；只有无标准出处的运行数据进 `/usr/videodownload` |
| 12 | 下载分片缓存 | 曾按内存盘语义放 `/tmp/videodownload/dl` | 阿龙明确：缓存跟随下载、和成品在一块 | 改为下载目录 `/.vdcache`（跟随 `download_path`），不进 `/usr/videodownload`、不占 RAM；每集合并后删除 |

> 说明：第 10 项为风格建议，不影响功能，本次不动，记录备查。第 11/12 项为 2026-12-11 19:59 后阿龙最终口径，覆盖此前所有临时方案。

# OpenWrt 影视下载管理器（luci-video-download）

> 一个跑在 OpenWrt / iStoreOS 软路由上的 LuCI 影视下载插件：多源聚合搜索、在线选集下载、m3u8/HLS 全自动解密合成、直链下载、任务管理与实时日志，全部在浏览器里完成，下好的文件直接放挂载硬盘，局域网电视随时播放。

- **当前版本**：3.2.1-32
- **包架构**：`all`（纯脚本，通吃 x86 / ARM / MIPS 等所有 OpenWrt 平台）
- **协议**：MIT
- **维护者**：openwrt-1983
- **兼容系统**：OpenWrt 21.02 / 22.03 / 23.05 / 24.10 及 iStoreOS 同代版本（LuCI 后端 Lua 5.1，新式 controller 写法全线可加载）
- **说明**：本项目由 AI 辅助开发完成。

---

## 目录

1. [它能做什么](#1-它能做什么)
2. [功能详解](#2-功能详解)
3. [界面导览](#3-界面导览)
4. [安装与升级](#4-安装与升级)
5. [快速上手](#5-快速上手)
6. [配置项说明](#6-配置项说明)
7. [源（视频站接口）说明](#7-源视频站接口说明)
8. [API 接口列表](#8-api-接口列表)
9. [目录结构与路径约定](#9-目录结构与路径约定)
10. [技术架构与实现细节](#10-技术架构与实现细节)
11. [常见问题](#11-常见问题)
12. [版本记录](#12-版本记录)
13. [开发构建](#13-开发构建)

---

## 1. 它能做什么

一句话：**把路由器变成一个 24 小时开机的影视下载机，用网页远程管理。**

- 🔍 **多源聚合搜索**：同时搜索几十上百个视频站接口，一次出结果、自动去重。
- 🎞️ **m3u8 / HLS 全自动下载**：AES-128 加密自动解密、分片自动合并，`auto` 模式优先用 Python 引擎，绕开 OpenWrt 精简 FFmpeg 的硬解坑。
- ⚡ **两种下载方式**：分片下载（边下边缓存、断点友好）和不分片直写（省临时空间），批量选集自由选。
- ⬇️ **直链下载**：贴一个 mp4 / m3u8 链接就能下，也支持一次贴一批。
- 📋 **任务管理**：下载中 / 排队 / 暂停 / 完成 / 失败一目了然，支持全部开始、暂停、继续、取消、清理。
- 📊 **实时日志 + 总下载速度**：实时看每个任务的进度、速度、日志，顶部大卡片汇总当前**总下载速度**。
- 🔞 **成人源开关**：默认关闭，勾不勾你自己定。
- 🖼️ **封面代理与缓存**：由路由器抓封面图，绕开浏览器 DNS / 证书问题，缓存 7 天可手动刷新。
- 💾 **刷机不丢数据**：任务、源列表、封面缓存放 `/usr/videodownload`，通过 OpenWrt 官方 `/lib/upgrade/keep.d/luci-video-download` 备份，升级固件自动带回；不碰 `/etc/sysupgrade.conf`。

---

## 2. 功能详解

### 2.1 搜索

- 多源**并发**搜索（线程方式，规避 OpenWrt Python 拆包缺 `concurrent.futures` 的坑），单源超时 ≤ 5 秒，全局 12 秒时间预算，到点用已收集结果先返回，慢源不拖死整次搜索。
- **匹配精度 7 档可调**：关闭过滤 / 0.5 / 0.6 / 0.7 / 0.8（推荐默认）/ 0.9 / 1.0（精确）。命中后自动剥掉 `第N集`、`HD`、`4K`、`1080p`、年份、`国语`、`完整版` 等噪声再算相关度，根治"精度调到 1.0 还混进《狂飙突进》《狂飙兄弟》"这类蹭字结果。
- 搜索时可选**指定源**或全部启用源；可选是否包含成人源（仅本次生效，不改配置）。
- 结果按源顺序汇总、按 `(片名, 类型)` 去重；无结果时给出**每源诊断明细**（请求地址、返回条数、错误原因）和差异化提示，不用去 `logread` 里翻。
- **搜索历史**保存在浏览器本地（最多 200 条），点一下回填关键词，可单删、多选删、清空。

### 2.2 选集与下载

- 点搜索结果打开详情，**集数解析**能处理畸形播放串（把藏在 `$$$` 里的第二套线路拆出来、按集名去重、优先保留 m3u8 直链），根治"23 集显示成 45 集""35 集显示成 67 集"。
- **多线路支持**：同一部剧有多条播放线路可切换，每集最多携带 3 条备用线路地址，主线路失败自动换备用，任一成功即止。
- 选集弹窗里可勾选多集批量下载，两个按钮：
  - **🧩 分片下载**：分片下到缓存目录，全部完成后按顺序合并成最终 `.ts`。
  - **⚡ 不分片下载**：每片下载解密后直接追加写入最终文件，不落临时分片、不做合并，省空间。
- 单集 / 直链下载可指定**引擎**：⚡自动（推荐）、🎞️FFmpeg、🐍Python；可指定归类**文件夹名**（不同源下同名剧不会互相覆盖，自动带源名后缀）。
- 下载成品为 `.ts` 视频文件，放挂载硬盘的下载目录，电视 / 播放器通过局域网 SMB / DLNA 直接播放。

### 2.3 下载引擎与加密

- `auto` 模式：**m3u8 一律 Python 引擎优先**，自带 AES-128 解密，不碰 FFmpeg 的坏硬解；只有 Python 失败且装了 FFmpeg 时才用 FFmpeg 兜底。直链走 Python。
- **AES-128-CBC 解密**：openssl 优先（`-nopad` 保留 188 字节 TS 包对齐，约 0.01 秒 / 600KB，比纯 Python 快约 800 倍），openssl 不可用时回退内置纯 Python AES 实现（已过 FIPS-197 标准向量验证）。
- 支持 master playlist 自动跟随（最多 3 层）、`AES` / `NONE` 交替的 KEY、显式 IV；解密 key 用 curl 以**二进制**下载，避免文本方式损坏密钥。
- FFmpeg 引擎加固：输入侧 `-c:v copy` + `-hwaccel none` 杜绝精简版 `h264_v4l2m2m` 探测卡死；`-hide_banner -loglevel warning` 掐掉版本横幅让真实错误可见；带 20 秒探测看门狗，卡住自动切 Python。
- 限速：设置里填 MB/s（支持小数，0 = 不限速），**单任务**上限，FFmpeg / curl / 直链三条路径都生效。
- 并发调度：可选「一集一集下 / 限 N 集一起下（1-99）/ 全部一起下」，改完设置排队任务立即按新上限抢槽。

### 2.4 源管理

- 极简添加：**贴一个地址就行**，自动判断是订阅、单条 API 还是导航页，智能推断接口。
- 高级手动填：搜索接口（用 `{keyword}` 占位）、详情接口（用 `{id}` 占位），添加前可先测试。
- **TVBox 订阅批量导入**：URL 或粘贴 JSON，自动只收 `type=1` 可搜索的标准 JSON API，跳过爬虫源 / 不可搜索 / 重复项，自动补 `wd={keyword}` 参数。
- **文件上传导入**：一次最多 99 个文件，支持 4 种常见配置格式（苹果 CMS `api_site`、sites 数组、kn.json 的 `settings.sources` / `premiumSources`、单条 API），可为导入的源加统一前缀。
- 每个源可单独测试、编辑、启停、删除；内置 7 个默认源开箱即用，上限 9999 个。

### 2.5 任务管理

- 状态：下载中 / 合并中 / 等待中 / 排队中 / 已暂停 / 已完成 / 失败 / 已取消；按优先级排序，正在下载的永远在最上面。
- 批量操作：全部开始（重试失败 / 取消的）、全部暂停、全部继续、全部取消、清除已完成失败、清除全部（只清任务和未完成分片，**不动成品**）。
- **暂停是真挂起**：FFmpeg 用 `SIGSTOP/SIGCONT` 冻结进程，Python 循环每秒检查暂停状态；取消会真正终止进程。
- 并发安全：任务表用可重入锁 + 原子写（临时文件 + `os.replace` + `fsync`），根治多线程并发覆盖导致"任务建了不动 / 消失 / 进度乱跳"；被清除的任务有废弃隔离，旧线程无法把失败状态"复活"回来。

### 2.6 实时日志与速度

- **总下载速度大卡片**：页面顶部蓝色渐变，42px 大字显示当前所有下载中任务的速度总和，右边显示"N 个任务下载中"，每 2 秒自动刷新。
- 逐任务速度监控：名称、状态、进度条、速度、已下大小。
- 全局实时日志：每 2 秒刷新，状态行按状态着色，失败原因逐行展开，可按任务过滤、暂停自动刷新、清空显示。
- 一键复制（HTTP 环境也能用）、一键导出 `.txt`（带导出时间和任务日志）。
- 每任务完整日志落盘到 `/usr/videodownload/logs/<任务ID>.log`：Python HLS / 直链 / ffmpeg 三条路径都写，含线路重试、分片进度、完成与失败原因。

### 2.7 设置

- 下载目录、API 端口、FFmpeg 线程数（按 CPU 核心数生成）、下载限速、下载方式、并发集数、分片缓存上限（默认 256MB，1-4096MB）、严格匹配开关，保存后即时生效。
- **改 API 端口后自动重启后端**，不需要手动干预。
- 设置页还带搜索记录管理和依赖安装命令提示。

---

## 3. 界面导览

装好后在 LuCI 菜单 **服务 → 影视下载** 打开。顶部有标题、FFmpeg 状态徽章、源数量徽章（每 15 秒刷新）。固定 6 个标签页：

| 标签 | 用途 |
|---|---|
| 🔍 搜索下载 | 输入关键词搜片，选精度 / 选源 / 成人开关，点结果选集下载 |
| 📚 源管理 | 添加、测试、编辑、删除视频源；订阅 / 文件批量导入 |
| ⬇️ 直链下载 | 贴 mp4 / m3u8 链接下载，单条或批量 |
| 📋 任务管理 | 查看下载进度、暂停 / 继续 / 取消 / 重试 / 清理 |
| 📊 实时日志 | 总下载速度卡片、逐任务速度、实时日志、复制导出 |
| ⚙️ 设置 | 下载路径、端口、线程、限速、并发、缓存、匹配精度、搜索记录 |

刷新页面会回到搜索页，但搜索词、结果和选中的源会自动恢复，不会"一刷新全没了"。

---

## 4. 安装与升级

### 4.1 依赖

先装依赖（命令行或 LuCI 软件包页）：

```sh
opkg update
opkg install python3-light python3-urllib python3-uuid ffmpeg
```

后端只用 Python 标准库，不需要 `pip` 装任何包。FFmpeg 可选但建议装（作为兜底引擎）。

### 4.2 安装 ipk

从 [GitHub Releases](https://github.com/openwrt-1983/luci-video-download/releases) 下载最新版 `ipk`，传到路由器后：

```sh
opkg install luci-video-download_3.2.1-32_all.ipk
```

或直接在 LuCI「系统 → 软件包 → 上传软件包」里安装。

装完会：创建下载目录、清 LuCI 缓存并重启 uhttpd、开机自启并立即启动后端。刷新浏览器后菜单里出现「服务 → 影视下载」。

### 4.3 升级

直接装新版 ipk 即可：

```sh
opkg install luci-video-download_新版本_all.ipk
```

升级**不会清空** `/usr/videodownload` 里的任务、源列表、封面缓存，也不会动下载好的成品；后端会重启加载新代码。版本号从 opkg 安装记录读取，页面显示的永远是真实安装版本。

### 4.4 源码目录的脚本逐个说明

源码根目录里有一批 `.sh` 脚本，是项目迭代过程中积累的安装 / 部署 / 编译 / 卸载工具。**日常使用只需要 4.2 的 ipk 安装方式，这些脚本平时用不到**；它们 mostly 是开发调试和历史遗留。下面按用途逐个说明，并注明哪些已过时。

#### 一、安装类（把程序装到路由器）

| 脚本 | 作用 | 怎么用 / 什么时候用 |
|---|---|---|
| `install.sh` | **本地源码安装**。从脚本所在目录读取 `files/`、`luasrc/`、`root/` 下的源码，先装依赖（python3 + ffmpeg + luci-base），再拷贝到 OpenWrt 标准路径，写 2 个默认源，建下载目录，最后启动服务。 | 在路由器的源码目录里执行 `sh install.sh`。适合源码已拷到路由器、不想打包的场景。⚠️ 脚本内下载目录写死 `/mnt/sdb1/downloads`（旧路径），和你现在的 `/mnt/sdc1/downloads` 不一致，用前要改，或装完到设置里改下载目录。 |
| `bootstrap.sh` | **一键在线安装**。和 `install.sh` 类似，但源码是从 GitHub 仓库在线下载（`wget`/`curl`），不用先把源码拷到路由器。装依赖 → 下载 5 个核心文件 → 装到标准路径 → 启服务。 | 在路由器上执行 `wget -O - <仓库地址>/bootstrap.sh | sh`。⚠️ 同样是旧路径 `/mnt/sdb1/downloads` 和旧源位置 `/etc/config/videodownload_sources.json`，属于早期引导脚本，现在已经不推荐，用 ipk 更稳妥。 |
| `manual-install.sh` | **手动解包 ipk 安装**。不走 opkg，自己用 `ar x` 解开 ipk，手动把里面的文件拷到标准路径，再执行包内 `postinst`、启动服务。 | 用于 opkg 不可用、或想看 ipk 里到底装了什么的场合。⚠️ 脚本里 ipk 文件名写死 `3.2.0-1` 版（`manual-install.sh` 第 25 行），用当前版本前要改这个路径。 |

#### 二、部署类（开发调试最常用）

| 脚本 | 作用 | 怎么用 / 什么时候用 |
|---|---|---|
| `deploy-direct.sh` | **免编译直部署**。有 SSH 权限就直接把源码文件传到路由器标准路径并启服务，完全不用打包 ipk。路径与 Makefile 完全一致（含 `/usr/videodownload`、下载盘 `.vdcache`、keep.d 备份清单）。远程模式靠 python3 + paramiko（脚本会自动检测安装），本地模式只要系统自带的 `cp`/`mkdir`。 | 两种用法：① 开发机上远程推：`bash deploy-direct.sh <设备IP> [用户] [密码]`，例 `bash deploy-direct.sh 192.168.1.251 root admin`；② 设备本地跑：`bash deploy-direct.sh --local`。适合改完代码想立刻验证、不想重新打包的开发调试。**这是这批脚本里路径最新、最推荐的一个。** |

#### 三、编译 / 打包类（生成 ipk）

| 脚本 | 作用 | 怎么用 / 什么时候用 |
|---|---|---|
| `build-sdk.sh` | **用 OpenWrt SDK 正式编译**。 Versions 从 Makefile 动态读取（不用手改脚本），6 步：同步源码到 SDK 包目录 → 校验 → 清旧产物和损坏的 scan 缓存 → `make compile` → 产物归位到源码目录（统一改名 `_all.ipk`）→ 打印 SHA256。遵守"只留最新版本、删旧包"的规则。 | 在有 OpenWrt SDK 的 Ubuntu 编译机上 `bash build-sdk.sh`。⚠️ 当前这个开发环境里 SDK 的 `touch`/`prepare-tmpinfo` 会卡住，编不了，实际发版走的是内存重打包；脚本本身保留作为标准编译途径。 |
| `build-ipk-on-router.sh` | **在路由器本机打 ipk**。不依赖 SDK：从 GitHub 下载源码 → 设权限 → 写 `DEBIAN/control`、`postinst`、`prerm` → 按 OpenWrt 官方格式（gzip 外层 + tar 容器，**不是 Debian ar**，ar 包 opkg 不认）打包 → 验证 → 可选直接安装。 | 在路由器上 `wget -O - <仓库地址>/build-ipk-on-router.sh | sh`。⚠️ 版本号写死 `3.2.1-1`，且不带最新的 keep.d / 中文说明文件，属于老打包脚本，仅作参考。 |

#### 四、卸载 / 清理类

| 脚本 | 作用 | 怎么用 / 什么时候用 |
|---|---|---|
| `uninstall.sh` | **卸载插件**。停服务 → opkg 卸载 → 删程序文件和 LuCI 缓存 → 重启界面。**关键：用户数据一律保留**——`/usr/videodownload` 里的源列表、任务、封面、搜索历史、版本文件，下载成品和分片缓存，以及 keep.d 备份条目都不删。误卸载再装回，数据原样还在。 | `sh uninstall.sh`。符合"重装不清空数据"的要求，是推荐的卸载方式。 |
| `clean-install.sh` | **彻底清理后重装**。停服 → opkg 卸载 → 删掉程序文件、主配置和源配置、LuCI 缓存 → 装依赖 → 装你指定的 ipk → 启服务 → 调 API 验证。比 `uninstall.sh` 狠得多。 | `sh clean-install.sh <IPK路径>`，不传参默认 `/tmp/luci-video-download_3.2.1-1_x86_64.ipk`（旧名，要按实际改）。⚠️ **会删 `/etc/config/videodownload` 和源配置**，只有想完全从头开始时才用；一般升级直接 opkg install 覆盖即可，不要碰这个。 |

#### 五、ipk-control/ 目录（打包时的控制脚本，不是手动运行的）

这些文件不是给你直接执行的，而是打 ipk 时写进包的控制脚本源码：

| 文件 | 作用 |
|---|---|
| `control` | 包的元信息：包名、版本、架构（`all`）、依赖、维护者、描述。opkg 靠它识别版本和依赖。 |
| `conffiles` | 声明 `/etc/config/videodownload` 为配置文件，opkg 升级时会保留用户改过的配置。 |
| `preinst` / `postinst` | 安装前 / 安装后执行的脚本。`postinst` 负责写版本标记、清 LuCI 缓存、启服务、放好 keep.d 中文说明。 |
| `prerm` / `postrm` | 卸载前 / 卸载后执行的脚本。只停服务、删程序文件，**不清空运行数据**。 |

> 小结：**普通用户装 / 卸 / 升级只用 Releases 的 ipk + opkg，别碰这些脚本**；开发调试用 `deploy-direct.sh`；其余安装 / 打包脚本多为历史遗留，路径或版本写死，已在上面逐条标出，用前务必核对。

---

## 5. 快速上手

1. **装好插件**，打开「服务 → 影视下载」。
2. 到 **⚙️ 设置**：确认下载目录（默认 `/mnt/sdc1/downloads`，改成你挂载硬盘的实际路径），设置并发数、限速，点「保存全部设置」。
3. 到 **📚 源管理**：内置 7 个源开箱即用；要加更多就贴订阅地址或上传配置文件；想看成人源就打开搜索页的 🔞 开关（默认关）。
4. 到 **🔍 搜索下载**：输入片名回车，选精度（默认 0.8，要更准选 1.0），点结果 → 勾选要下的集 → 选「分片」或「不分片」→ 开始。
5. 到 **📋 任务管理** 看进度，到 **📊 实时日志** 看总速度和日志。
6. 下好的文件在下载目录里，按剧名 + 源名分文件夹，电视通过局域网共享播放。

---

## 6. 配置项说明

配置文件：`/etc/config/videodownload`（UCI，升级保留）。也可以在网页「设置」里改。

| 配置项 | 默认值 | 说明 |
|---|---|---|
| `download_path` | `/mnt/sdc1/downloads` | 成品下载目录，建议指向挂载硬盘 |
| `api_port` | `8899` | 后端 HTTP 端口（只监听 127.0.0.1），一般不用改 |
| `api_host` | `127.0.0.1` | 后端监听地址，固定本机 |
| `auto_start` | `1` | 开机自启 |
| `ffmpeg_threads` | `2` | FFmpeg 解码线程数，按 CPU 核心数选 |
| `speed_limit` | `0` | 单任务限速 MB/s，支持小数，0 = 不限速 |
| `download_mode` | `limited` | 下载方式：`serial` 一集一集 / `limited` 限 N 集 / `all` 全部一起 |
| `max_concurrent_downloads` | `3` | `limited` 模式下同时下载的集数，范围 1-99 |
| `tmp_cache_size` | 空（=256MB） | 分片缓存上限 MB，范围 1-4096 |
| `strict_match` | `1` | 严格匹配（相关性过滤）总开关 |
| `match_ratio` | `0.8` | 匹配精度档位 |

> 网页保存配置后：下载方式 / 并发 / 缓存 / 严格匹配 / 下载目录立即生效（运行中的任务下一集或重搜后应用）；限速 / FFmpeg 线程对新任务生效；改 API 端口自动重启后端。

---

## 7. 源（视频站接口）说明

插件只认标准 VOD JSON API（`type=1`，苹果 CMS 风格），格式：

```json
{
  "id": "源ID",
  "name": "源名称",
  "enabled": true,
  "search_url": "https://example.com/api/vod/?ac=list&wd={keyword}",
  "detail_url": "https://example.com/api/vod/?ac=detail&ids={id}",
  "timeout": 12
}
```

- `search_url` 必须带 `{keyword}` 占位，返回 `{"list": [...]}`。
- `detail_url` 必须带 `{id}` 占位，返回详情和 `vod_play_url` 播放列表。
- 可选 `is_adult: true` 标记为成人源（导入时默认禁用）。

**注意**：TVBox 订阅里常见的 `type=3` 爬虫源（需要 JS / spider 插件）本插件不支持，导入时会自动跳过；必须是有 `?ac=list&wd={keyword}` 这种 JSON 接口的 `type=1` 源。源列表运行时保存在 `/usr/videodownload/videodownload_sources.json`。

---

## 8. API 接口列表

后端监听 `127.0.0.1:8899`（可改），LuCI 控制器代理转发。响应统一为 JSON（封面代理 `/api/image` 返回二进制图片）。

**GET**

| 接口 | 说明 |
|---|---|
| `/api/image` | 封面图片代理（`url`，`force=1` 强制重抓） |
| `/api/sources` | 列出所有源 |
| `/api/adult-enabled` | 读成人源开关状态 |
| `/api/sources/test` | 测试单个源（带 `id`） |
| `/api/search` | 多源搜索（`keyword`、`sources`、`include_adult`、`ratio`） |
| `/api/detail` | 详情与剧集（`id`、`source`、`line`） |
| `/api/tasks` | 任务列表与统计 |
| `/api/log` | 单任务日志（带 `id`） |
| `/api/logs` | 全局实时日志（`task_id`、`n`） |
| `/api/config` | 读配置与缓存状态 |
| `/api/version` | 版本自检 |
| `/api/system` | 系统 / 依赖状态 |
| `/api/clear` | 清除已完成 / 失败任务 |
| `/api/clear-all` | 清除全部任务 |
| `/api/pause-all` / `/api/resume-all` / `/api/cancel-all` / `/api/retry-all` | 批量暂停 / 继续 / 取消 / 重试 |

**POST**（JSON body）

| 接口 | 说明 |
|---|---|
| `/api/sources/add` / `update` / `delete` | 源的增删改 |
| `/api/adult-enabled` | 成人源总开关（`enabled`） |
| `/api/sources/import` | 订阅 URL / JSON 导入 |
| `/api/sources/smart-add` | 智能添加（贴一个地址） |
| `/api/sources/bulk-add` | 批量添加 |
| `/api/sources/upload-files` / `upload-file` | 文件上传导入 |
| `/api/download` | 单个下载（`url`、`name`、`engine`、`folder`、`no_merge`） |
| `/api/download-batch` | 批量下载（`episodes`、`folder`、`no_merge`） |
| `/api/cancel` / `pause` / `resume` | 单任务取消 / 暂停 / 继续（带 `id`） |
| `/api/image/clear` | 清封面缓存（`urls`，空 = 全清） |
| `/api/config` | 保存配置 |

LuCI 侧入口：`/cgi-bin/luci/admin/services/videodownload/api`（代理）、`/start`（启动后端）、`/stop`（停止后端）。

---

## 9. 目录结构与路径约定

### 安装后的路径

| 路径 | 说明 |
|---|---|
| `/etc/config/videodownload` | 主配置（UCI，升级保留，conffiles） |
| `/etc/init.d/videodownload` | procd 启动脚本（START=99 / STOP=10） |
| `/usr/bin/video_downloader.py` | 后端 HTTP 服务 |
| `/usr/lib/lua/luci/controller/videodownload.lua` | LuCI 控制器（菜单 + API 代理） |
| `/usr/lib/lua/luci/view/videodownload/htm.htm` | LuCI 页面 |
| `/usr/videodownload/tasks.json` | 任务表 |
| `/usr/videodownload/logs/<任务ID>.log` | 每任务下载日志：**所有引擎都写入**（创建/启动/线路重试/分片进度/完成/失败/取消），不再只有 ffmpeg 的 stderr |
| `<下载目录>/.pic_cache/` | 封面缓存（跟随下载目录，上限 **512MB**；旧 `/usr/videodownload/pic_cache` 保留不删但不再写入） |
| `/usr/videodownload/videodownload_sources.json` | 源列表 |
| `/usr/videodownload/version.txt` | 版本回退文件 |
| `/lib/upgrade/keep.d/luci-video-download` | 刷机备份清单（带中文说明），OpenWrt 官方位置 |
| `/usr/videodownload/SYSUPGRADE-README.txt` | 刷机备份机制详细中文说明，`cat` 即可查看 |
| `/mnt/sdc1/downloads/` | 下载成品（默认，可改） |
| `/mnt/sdc1/downloads/.vdcache/` | 分片缓存（跟随下载目录，不占内存 / Flash） |
| `/mnt/sdc1/downloads/.pic_cache/` | 封面缓存（v31 起迁到数据盘，上限 512MB） |

刷机备份通过 `/lib/upgrade/keep.d/luci-video-download`（OpenWrt 官方为软件包留的位置）实现，**完全不碰 `/etc/sysupgrade.conf`**（保持系统原样）。刷机升级时任务、源列表会被备份带回；封面缓存与下载成品在挂载数据盘上，刷机本来就不动。装 / 卸 / 升级都**不会误删**这些数据。

### 源码目录结构

```
.
├── Makefile                      # OpenWrt 包定义（版本、安装路径、控制脚本）
├── files/
│   └── video_downloader.py       # 后端主程序
├── luasrc/
│   ├── controller/videodownload.lua
│   └── view/videodownload/htm.htm
├── root/etc/
│   ├── config/videodownload      # 默认 UCI 配置
│   └── init.d/videodownload      # 启动脚本
├── ipk-control/                  # ipk 控制脚本源码（见 4.4 第五节）
├── install.sh                    # 本地源码安装（旧路径，见 4.4）
├── bootstrap.sh                  # 在线一键安装（历史遗留，见 4.4）
├── manual-install.sh             # 手动解包 ipk 安装（见 4.4）
├── deploy-direct.sh              # 免编译直部署（开发推荐，见 4.4）
├── uninstall.sh                  # 卸载，保留数据（见 4.4）
├── clean-install.sh              # 彻底清理重装，会删配置（见 4.4）
├── build-sdk.sh                  # SDK 正式编译 ipk（见 4.4）
├── build-ipk-on-router.sh        # 路由器本机打包（历史遗留，见 4.4）
├── 规矩/                         # 开发过程文档（变更记录、调试记录、构建说明等）
└── README.md                     # 本文档
```

各脚本的详细作用、用法和注意事项见 [4.4 源码目录的脚本逐个说明](#44-源码目录的脚本逐个说明)。

另有一份可直接下载的纯文本清单 `文件清单与目录结构.txt`，把上面所有文件（含安装后、下载后产生的文件）逐条列出并说明，SSH 上去对照排查很方便。

### 完整目录结构树（源码 + 路由器）

**源码仓库：**

```
video-download/
├── Makefile                      # OpenWrt 包定义
├── README.md                     # 本文档
├── .gitignore                    # ipk 忽略（产物放 Releases）
├── 文件清单与目录结构.txt         # 可下载的全文件清单
├── files/
│   ├── video_downloader.py       # 后端主程序
│   ├── SYSUPGRADE-README.txt     # 刷机机制中文说明
│   └── keep.d-luci-video-download# 刷机备份清单
├── luasrc/
│   ├── controller/videodownload.lua
│   └── view/videodownload/htm.htm
├── root/etc/
│   ├── config/videodownload      # 默认 UCI 配置
│   └── init.d/videodownload      # 启动脚本
├── ipk-control/                  # 控制脚本（见 4.4）
├── 规矩/                         # 11 份开发文档
├── install.sh / bootstrap.sh / manual-install.sh / deploy-direct.sh
├── uninstall.sh / clean-install.sh
├── build-sdk.sh / build-ipk-on-router.sh
├── luci-video-download_3.2.1-32_all.ipk
└── 新建文本文档.txt               # 空文件（历史遗留）
```

**路由器上（安装 + 开始下载之后）：**

```
/
├── etc/
│   ├── config/
│   │   ├── videodownload               # 主配置
│   │   └── videodownload_sources.json  # 旧源路径（迁移后删，新装无）
│   ├── init.d/videodownload            # 自启动
│   └── sysupgrade.conf                 # 系统自带，插件不写
├── usr/
│   ├── bin/video_downloader.py         # 后端主程序
│   ├── lib/lua/luci/
│   │   ├── controller/videodownload.lua
│   │   └── view/videodownload/htm.htm
│   └── videodownload/                  # 运行数据（绝不清理，刷机备份）
│       ├── tasks.json                  # 任务表
│       ├── videodownload_sources.json  # 源列表
│       ├── version.txt                 # 版本标记
│       ├── .adult-default-off-v2       # 成人源迁移标记
│       ├── SYSUPGRADE-README.txt       # 刷机说明
│       └── logs/<任务ID>.log           # 每任务完整日志（所有引擎都写入）
├── lib/upgrade/keep.d/
│   └── luci-video-download             # 刷机备份清单（v30 起）
└── mnt/sdc1/downloads/                 ← 下载成品（默认路径，可改）
    ├── 剧集名_源名/*.ts|mp4             # 下载成品
    ├── .pic_cache/<hash>               # 封面缓存（≤512MB，v31 起）
    └── .vdcache/.vdparts-<任务ID>/      # 分片临时目录
        └── seg_00001.ts ...            # 分片（合并完自动删）
```

---

## 10. 技术架构与实现细节

- **架构**：LuCI（Lua 控制器 + HTML 视图）→ 本地 HTTP 代理 → Python 后端（`ThreadingHTTPServer`，多线程）。前端纯原生 JS，无外部依赖。
- **兼容性处理**：
  - 只用 Lua 5.1 语法写 controller，`local M = {...} return M` 新式写法，OP21~OP24 通用。
  - 规避 OpenWrt Python 拆包缺 `ssl`、`uuid`、`idna`、`concurrent.futures` 的坑：https 失败用系统 `curl -k` / `wget --no-check-certificate` 回退；并发用裸线程；域名用逐标签 punycode。
  - UCI 脏值（历史引号污染）四处清洗，非法监听地址回退 `127.0.0.1`，杜绝 crash loop。
- **稳定性设计**：任务表可重入锁 + 原子写；废弃任务隔离；FFmpeg 探测看门狗 + 自动兜底；清除缓存与任务分离（绝不动成品）。
- **速度 / 进度**：ffmpeg 用独立 stat 线程 + `-progress` 双通道；Python 按字节差分算速度；统一格式化为 B/s → KB/s → MB/s → GB/s。
- **版本读取**：优先从 `/usr/lib/opkg/status` 读安装版本，回退 `version.txt`，页面永远显示真实版本。

---

## 11. 常见问题

**Q：菜单里找不到「影视下载」？**
安装脚本会清 LuCI 缓存并重启 uhttpd；如果还看不到，手动执行 `rm -rf /tmp/luci-*cache && /etc/init.d/uhttpd restart`，然后强刷浏览器。

**Q：后端没反应 / 徽章不显示？**
先看依赖装齐没：`opkg install python3-light python3-urllib python3-uuid ffmpeg`；再 `logread | grep -i video` 看日志；或在路由器前台直跑 `python3 /usr/bin/video_downloader.py 8899 127.0.0.1` 看第一行报错。

**Q：搜不到结果？**
搜索页无结果时会展开每源诊断，看具体错误。多半是源接口失效或不是 `type=1` JSON API；精度调太高也会过滤掉结果，试试 0.8 或关闭过滤。

**Q：下载进度不动 / 加密视频下不下来？**
新版本已修复：AES key 二进制下载、openssl 优先解密、Python HLS 优先、FFmpeg 探测看门狗。确保已升级到最新版。

**Q：改端口后连不上了？**
新版保存端口会**自动重启后端**；老版本需手动 `/etc/init.d/videodownload restart`。确认 LuCI 菜单能打开即可（控制器会从 UCI 读新端口）。

**Q：升级 / 重装会丢任务吗？**
不会。`/usr/videodownload` 里的任务、源列表、封面缓存保留，成品也不动。只有网页里点"清除全部任务"才会清任务（且不动成品）。

---

## 12. 版本记录

- **3.2.1-32**：修复「成人源 / 单集资源搜得到、点开却没有下载链接」——播放地址没有 `集名$` 前缀时（单条 m3u8、`#` 或 `$$$` 分隔的纯地址）不再被丢弃，自动补集名「正片」或「第N集」；原有 `第N集$URL`、`$$$` 内嵌线路、`###` 多线路解析逻辑不变。
- **3.2.1-31**：修复「每任务下载日志是空的」——Python HLS 兜底 / 直链 / ffmpeg 三条路径全部写入 `<任务ID>.log`，含线路重试、分片进度、完成与失败原因，ffmpeg 日志改为追加不再截断；封面缓存从 `/usr/videodownload/pic_cache` 迁到下载目录 `.pic_cache`，上限 32MB → **512MB**，旧缓存目录原样保留不删。
- **3.2.1-30**：刷机备份清单改用 OpenWrt 官方的 `/lib/upgrade/keep.d/luci-video-download`，**彻底不再碰 `/etc/sysupgrade.conf`**（保持系统原样）。keep.d 文件与详细文档都带完整中文说明，刷机照样保住源/任务/封面。
- **3.2.1-29**：把 `/etc/sysupgrade.conf` 的详细中文说明**直接写进该文件本身**（安装时写一次、每次启动自愈，全是 `#` 注释不影响系统读取），打开 `cat /etc/sysupgrade.conf` 即看懂这个文件干嘛用、每行什么意思、为什么不能删 `/usr/videodownload`。
- **3.2.1-28**：新增并随包安装 `/usr/videodownload/SYSUPGRADE-README.txt`——`/etc/sysupgrade.conf` 的详细中文使用说明（作用原理、刷机流程、验证命令、常见问题），SSH 上去 `cat` 即可查看。
- **3.2.1-27**：修复 Makefile / 卸载脚本里残留的"安装/卸载清空 /usr/videodownload"隐患，全项目不再清理源列表、任务、封面等运行数据；`/etc/sysupgrade.conf` 备份条目一律保留。
- **3.2.1-26**：实时日志页新增醒目「下载总量」卡片（已下载 / 预计总量、进度条、完成集数，实时刷新并自动计入新加任务）。
- **3.2.1-25**：实时日志页新增醒目总下载速度卡片；设置参数生效核查，改 API 端口自动重启后端；成人源默认关闭且勾选由用户决定。
- **3.2.1-19 ~ 24**：根治 FFmpeg `h264_v4l2m2m` 报错（m3u8 改 Python HLS 优先）；文件夹名带源名；批量下载分片 / 不分片双按钮；重装不清空运行数据；任务排序与添加顺序修正。
- **3.2.1**：修复加密 HLS 下载卡死、集数翻倍；多线路中位数选集；并发锁、批量秒返回、畸形播放串拆解、精度过滤重写、封面代理等大量稳定性改造。
- **3.2.0**：改为 FFmpeg 全自动解密合成，去掉 aria2，包名改为 `luci-video-download`。
- 更早的 v3.1 / v3.0 / v1 / v2 为概念与过渡版本，已废弃。

详细逐条变更见 `规矩/CHANGELOG.md`；调试过程见 `规矩/真机调试记录-2026-12-11.md`、`规矩/BUILD_LOG.md`。

---

## 13. 开发构建

- **产物发布**：ipk 上传到 [GitHub Releases](https://github.com/openwrt-1983/luci-video-download/releases)；源码仓库不跟踪 ipk（`.gitignore` 忽略），每次打包只保留最新版本、删掉旧包。
- **版本号**：`MAJOR.MINOR.PATCH-revision`，对应 Makefile 的 `PKG_VERSION` 与 `PKG_RELEASE`、`ipk-control/control` 的 `Version`、`ipk-control/postinst` 写入的版本串，四处要一致。
- **正式编译**：`build-sdk.sh` 用 OpenWrt SDK 编译（产物是 gzip 压缩的 tar 包，busybox opkg 只认这种格式；Debian `ar` 手工包会报 Malformed）。
- **快速部署**：`deploy-direct.sh <IP> <用户> <密码>` 通过 SSH 直接推送源码到标准路径并启服务，免去编译，适合开发调试。
- **所有脚本的逐个说明**（安装 / 部署 / 编译 / 卸载 / 控制脚本，含过时提醒）：见 [4.4](#44-源码目录的脚本逐个说明)。
- 更多构建细节见 `规矩/BUILD.md`、`规矩/RELEASE.md`、`规矩/ADR.md`。

---

*本文档由 AI 辅助编写，功能描述基于源码与实际调试记录整理。如有出入，以源码为准。*

# 版本记录

## v3.2.1 - 2026-12-11 (当前 Release)

### postinst 全新安装自动启用全部后台服务（2026-12-11 13:51）
- 🔧 安装后脚本完善为：建下载目录 → 清 LuCI 缓存 → uhttpd `enable`+`restart` → videodownload `enable`+`start`（全新安装用 start 更稳）→ sleep 1 自检进程、没起来补启一次。
- 📝 全过程写入 `/tmp/videodownload-install.log`，装完可直接 `cat` 看后端是否成功启动。
- ✅ IPK 包内 postinst 8 项校验全过。

### 根治 LuCI 缓存导致改动不生效（2026-12-11 13:47）
- 🐛 装了新包仍显示旧提示文案；根因是 LuCI 的 `/tmp/luci-modulecache`、`/tmp/luci-templatecache`、`/tmp/luci-indexcache` 缓存未清，uhttpd 一直跑旧 controller.lua，服务端代理代码改了几次都没真正生效。
- 🔧 IPK `postinst` 增加：删除三处 LuCI 缓存 + 重启 uhttpd + 重启 videodownload 后端，保证升级后加载新代码。
- 📚 依据 OpenWrt 官方论坛（jow/hnyman）及多方资料：LuCI 组件升级后必须清 `/tmp/luci-*` 缓存；浏览器 Ctrl+F5 只解决前端缓存，解决不了服务端 lua 缓存。
- ✅ git 提示文本对比坐实（旧文案=584da9a，新文案=da0c782）；重打包内 postinst 校验通过。

### 修复导入时"后端服务无响应"（2026-12-11 13:42）
- 🐛 LuCI 代理 `curl --max-time 10` 太短，批量导入写盘易超时；后端 HTTPServer 单线程，一个慢请求堵死全部，重启也没用。
- 🔧 代理 POST 超时 10→60 秒、GET 10→30 秒；错误信息带 logread/ps 诊断命令。
- 🔧 后端 `SafeHTTPServer` 改 `ThreadingMixIn` + `daemon_threads`，每请求独立线程，保留 server_bind 绕 idna。
- ✅ 本地并发 5 请求全 200；重打 IPK 包内校验通过。

### 支持 kn.json 配置格式（2026-12-11 13:39）
- 🐛 kn.json 顶层是 `settings.sources`(56) + `settings.premiumSources`(32)，地址字段 `baseUrl`，旧解析器只认 `api_site`/`sites`+`api`，误报"格式不对"。
- 🔧 新增 settings 分支：`baseUrl`→`api`，premium/adult 组打 `is_adult` 标记（导入全收、搜索时过滤）。
- ✅ 真实 kn.json 实测导入 87 个源（31 个成人标记）、跳过 1 个同名重复；重打 IPK 包内校验通过。

### 上传名称前缀默认用文件名（2026-12-11 13:38）
- 🔧 前缀框留空时，后端按每个文件自身文件名（去后缀）派生前缀，多文件各自独立；填了则统一覆盖。
- 🔧 选文件后界面显示默认前缀提示（单文件显示名、多文件显示数量），placeholder 改"留空=用文件名前缀"。
- ✅ 模拟 config.json→config、电影订阅.txt→电影订阅，源名正确；重打 IPK 包内校验通过。

### FFmpeg 线程数菜单补 3 + 修复回选（2026-12-11 13:36）
- 🐛 线程数下拉只有 1/2/4 没有 3；且 `setSel()` 只置匹配项 selected、不清空旧选中，后端存了 3 时界面回选失败，看起来像"没存进配置"。
- 🔧 菜单补 `<option value="3">3</option>`（1/2/3/4 全）；`setSel()` 改为先清空所有 option 再按字符串精确选中。
- 🔍 实测写端正常：`ffmpeg_threads=3` 会 `uci set videodownload.main.ffmpeg_threads=3` + commit；配置文件本就有 8899 和线程数。
- ✅ 重打 IPK，包内校验菜单/回选/保存链路/配置文件齐全。

### API 端口框显性显示 8899（2026-12-11 13:34）
- 🐛 HTML 里虽有 `value="8899"`，但 `vdLoadConfig()` 用后端返回值覆盖、浏览器也可能恢复空值，导致框里看不到数字。
- 🔧 三重保险：HTML 写死 value+placeholder；`vdLoadConfig()` 只在后端值是纯数字时采用否则 8899；页面初始化 IIFE 再兜底一次。
- 🔧 输入框 `type=number` → `type=text inputmode=numeric`，避免主题渲染异常，手机仍出数字键盘。
- ✅ 重打 IPK，包内校验 value/双重兜底/依赖/config 8899 齐全。

### 成人开关语义纠正：导入全收、搜索才筛、开关不持久化（2026-12-11 13:30）
- 🐛 上一版把"搜索时跳过成人源"误做成"导入时跳过成人源"，且开关写进 UCI 设置页。
- 🔧 导入函数去掉 include_adult：成人源全部入库并打 is_adult 标记；`search_video()` 改为按请求参数过滤，
  `/api/search` 从 query string 取 `include_adult`（默认 False）。
- 🔧 复选框从设置页移到搜索页，默认不勾选、刷新即复位、不写配置文件；`vdResetAdultSwitch()` + pageshow
  覆盖浏览器表单恢复；`save_config()` 清理旧版本写入的 UCI 残留。
- ✅ 本地模拟导入（成人+普通）全收通过；按官方 gzip+tar 重打 IPK，包内 control/前后端代码校验通过。

### 根治后端第 3 次崩溃：启动 HTTPServer 缺 idna 编码（2026-12-11）
- 🐛 uuid、concurrent.futures 修好后，横幅能完整打印（FFmpeg ✅ 正常），但启动仍在
  `HTTPServer(...)` 崩 `LookupError: unknown encoding: idna`
  （`socket.py:793 getfqdn`）——标准 server_bind 内部调 getfqdn 要用 idna 编解码器，
  OpenWrt 把它拆到 python3-codecs，python3-light 不含。
- 🔧 **根治**：自定义 `SafeHTTPServer.server_bind()` 跳过 `getfqdn()`，server_name 直接用 host
  （仅影响 Server 头/日志，无功能影响）。本地模拟缺 idna 环境实测：原版崩、新版正常响应。
- 📝 DEPENDENCY.md 记录这第三个拆包坑与官方依据。
- 📦 重打 _all IPK。

### 根治后端第 28 行崩溃：去除 concurrent.futures 依赖（2026-12-11）
- 🐛 uuid 修好后后端又在**第 28 行**崩 `from concurrent.futures import ...`：
  OpenWrt 的 python3-light 把 concurrent.futures 也拆成独立包，缺了直接 ModuleNotFoundError →
  procd crash loop → 8899 起不来 → 徽章永远"未安装"（同一坑第二次）。
- 🔧 **根治**：多源并发搜索改用标准库 `threading.Thread` 分批并发重写，彻底不依赖 concurrent.futures
  （threading 是 python3-light 自带核心模块）。实测 7 源 14 条结果汇总正常。
- 📝 DEPENDENCY.md 记录此坑与官方依据，Python 依赖清单同步更新。
- 📦 重打 _all IPK（SHA256 999ee1a7...），包内验证无 concurrent.futures import。

### 清除 aria2 残留死代码 + 修复徽章 API 路径（本轮）
- 🐛 修复 FFmpeg 徽章永远显示"未安装"的真正根因：前端 `vdApi('GET','/system')` 漏了 `/api` 前缀，
  经 LuCI 代理转发成 `8899/system`（后端只有 `/api/system`）→ 404 非 JSON → 前端拿不到 `ffmpeg_installed`。
  同类修正 `/logs`→`/api/logs`、`/tasks`→`/api/tasks`（×2），全部 25 处调用均与后端路由一致。
- 🧹 删除 aria2 残留死代码（v3.2 起已停用但代码未清）：`start_aria2c_if_needed`/`aria2_rpc`/`monitor_aria2`
  三个从未被调用的函数、全局变量、cancel/pause/resume 与 `/api/tasks` 里的 aria2_gid 分支、
  配置模板的 `thread_num`/`aria2_port`、启动横幅与文件头旧注释。
- 🧹 移除前端失效的暂停/继续按钮（Python/FFmpeg 下载不支持暂停，原靠 aria2_gid，点了无反应），
  保留取消/日志；后端 `/api/pause`、`/api/resume` 死接口一并删除。
- 🎨 头部蓝框 `#2c3e6b`→深青绿 `#0f766e`，副标题 12px→13px 加粗，徽章默认色配套调整，解决标语白字看不清。
- 📦 删除旧 x86_64 IPK，仅保留 `luci-video-download_3.2.1-1_all.ipk`；py 语法、包内文件全程校验通过。

### 按 OpenWrt 官方规范整改（详见 规矩/OPENWRT_STANDARD.md）
- 🏗️ Makefile 加 `PKGARCH:=all`：本项目纯脚本，应产出通吃所有架构的 all 包（原先是 x86_64 专属）
- 🏗️ 加 `URL`、修正头部许可证注释（GPL v3 → MIT）、删除无意义的 Build/Prepare/Build/Compile
- 🏗️ 加 `Package/conffiles`（/etc/config/videodownload），升级保留用户配置
- 🏗️ postinst/prerm 加 `${IPKG_INSTROOT}` 守卫：避免镜像构建期在 host 上误启服务（官方明确警告）
- 🏗️ init.d：which 硬编码改 `command -v`、命令显式用 `/usr/bin/python3`、respawn 补官方阈值参数、清 python3-json 残留提示
- 🏗️ build-ipk-on-router.sh 同步 conffiles + IPKG_INSTROOT 守卫
- 🏗️ IPK 重打为 `luci-video-download_3.2.1-1_all.ipk`（Architecture: all）

### 核心修复：后端崩溃导致"装了 ffmpeg 却显示未安装"
- 🔴 **补 python3-uuid 依赖**：OpenWrt 把标准库拆成独立 ipk，`python3-light` 不含 uuid。
  后端 `import uuid` 直接 `ModuleNotFoundError` 崩溃 → procd crash loop → 8899 端口起不来 → 徽章永远显示"FFmpeg 未安装"。
  根因与 ffmpeg / aria2 是否安装无关。
  （json 是核心模块随 python3-light 自带，没有 python3-json 这个包，不要加）
- 📝 所有安装脚本 (install/clean-install/bootstrap/manual-install/build-ipk-on-router) 一并补上 python3-uuid
- 📝 Makefile `DEPENDS` + `build-ipk-on-router.sh` 的 control `Depends` 补 python3-uuid

### 排障命令 (备忘)
```
logread | grep -i procd                          # 看 crash loop N crashes
/usr/bin/video_downloader.py 8899 127.0.0.1 2>&1 # 前台看首行报错
curl -s http://127.0.0.1:8899/api/system         # 验证 API 是否正常
```

---

## v3.2.0 - 2026-12-08

### 核心改动
- 🔴 **ffmpeg 设为必须**（不再降级到 Python 分片下载）
- 🟢 **去掉 aria2**（直链用 Python urllib 直接下）
- 📝 **IPK 包名**：`luci-video-download`（内部路径保持 `videodownload` 兼容升级）

### 依赖变化
```
之前 v3.1: python3 + (ffmpeg 可选) + aria2 + luci
现在 v3.2: python3 + ffmpeg (必须) + luci
```

### 为什么？
用户明确表示：
1. 这是纯下载工具，下载完电视上看，不用在线播放
2. ffmpeg 必须要 —— 分片自动合成 MP4 是核心功能
3. 要打 ipk 安装到路由器测试

---

## v3.1.0 - 2026-12-08 (已废弃)

### 核心特性
- ffmpeg 可选（有就用，没有降级）
- aria2 + Python 双引擎
- IPK 包名：`videodownload`

### 问题
- 用户不想要 aria2，多一个依赖
- ffmpeg 不该可选，m3u8 必须要它合成

---

## v3.0.0 - 2026-12-08 (已废弃)

### 核心特性
- 多源聚合搜索 + TVBox 订阅导入
- LUCI 界面 4 Tab
- 后端 Python + FFmpeg + aria2

---

## v2.0 / v1.0 - 概念阶段

纯后端 Python 脚本，无 LUCI 界面，无 ipk 打包。

# 项目规划

## 项目定位

**luci-video-download** 是一个面向 OpenWrt 路由器的影视下载管理器。

核心诉求：**把网上的电视剧/电影下载到路由器硬盘，然后局域网共享给电视看。**

不是在线看视频的工具，是**纯下载工具**。

---

## 设计原则

| 原则 | 说明 |
|------|------|
| **极简依赖** | 只用 Python 标准库 + ffmpeg，不装 pip 包、不装 aria2 |
| **脚本优先** | 全是 .py / .lua / .sh，无编译二进制，ipk 架构 all |
| **FFmpeg 必须** | m3u8/HLS 必须走 FFmpeg 全自动合成（解密+合并+封装MP4） |
| **源可扩展** | 内置 JSON API 源 + TVBox 订阅导入，最多 99 个 |
| **LUCI 界面** | 路由器上配置和管理，不需要单独的 Web 服务端口 |

---

## 技术栈

```
┌─────────────────────────────────────────────┐
│ LUCI (lua)                                  │  ← Web 界面 / 菜单注册
├─────────────────────────────────────────────┤
│ Python 3 标准库                              │  ← 后端服务
│   http.server  - HTTP API                    │
│   urllib       - 搜索/下载/导入订阅          │
│   subprocess   - 调用 ffmpeg                │
│   json/threading/uuid/re/os                 │
├─────────────────────────────────────────────┤
│ FFmpeg (外部命令)                            │  ← m3u8 全自动合成
│   -allowed_extensions ALL                    │
│   -protocol_whitelist ... crypto            │
│   -c copy -bsf:a aac_adtstoasc              │
│   -movflags +faststart                      │
├─────────────────────────────────────────────┤
│ OpenWrt procd + init.d                      │  ← 开机自启
└─────────────────────────────────────────────┘
```

---

## 功能规划

### v3.2.0 (当前) ✅
- [x] LUCI Web 界面 (4 Tab)
- [x] 多源并发搜索 (最多 99 个)
- [x] TVBox 订阅导入 (type=1 JSON API)
- [x] m3u8/HLS → FFmpeg 自动合成 MP4
- [x] 直链 (mp4/mkv) → Python 直接下载
- [x] 开机自启 (procd)
- [x] 源管理 / 任务管理 / 设置

### v3.3.0 (计划)
- [ ] 下载完成后自动 Samba/DLNA 共享
- [ ] 下载完成通知 (Telegram/邮件)
- [ ] 下载队列优先级
- [ ] Episode 重命名 (自动剧名+季+集)
- [ ] Emby/Jellyfin 媒体库刷新

### v3.4.0 (远期)
- [ ] WebDAV 下载方式
- [ ] 种子下载集成
- [ ] 多用户权限
- [ ] 远程 API 令牌认证

---

## 目录结构

```
luci-video-download/
├── Makefile                     # OpenWrt 编译用
├── install.sh                   # 一键安装脚本
├── files/
│   └── video_downloader.py      # Python 后端核心
├── luasrc/
│   ├── controller/
│   │   └── videodownload.lua    # LUCI 菜单 + API 代理
│   └── view/videodownload/
│       └── htm.htm              # LUCI 前端 (单页应用)
├── root/
│   ├── etc/init.d/videodownload # 开机自启服务
│   └── etc/config/videodownload # UCI 配置模板
├── 规矩/                         # 📖 项目文档 (本目录)
│   ├── PLAN.md                   # 本文件 - 规划
│   ├── DEPENDENCY.md             # 依赖说明
│   ├── CHANGELOG.md              # 版本记录
│   └── RELEASE.md                # 发布流程
└── .gitignore
```

# 技术决策记录 (ADR)

## ADR-001: 包名 vs 内部路径

**日期**: 2026-12-08

**问题**: ipk 包名改了以后，内部 UCI 配置文件、init.d 脚本名、LUCI 菜单路径要不要一起改？

**决策**: 只改 PKG_NAME（ipk 文件名），内部路径保持 `videodownload`。

```
ipk 文件名:     luci-video-download_3.2.0-1_all.ipk  ← 对外
内部 init.d:    /etc/init.d/videodownload             ← 保持
内部 UCI:       uci get videodownload.main.xxx        ← 保持
内部 LUCI:      admin/services/videodownload          ← 保持
```

**原因**:
1. 升级时不破坏已有配置
2. 浏览器收藏夹里的 LUCI URL 不变
3. procd 管理 init.d 脚本不会因为 rename 出问题

---

## ADR-002: FFmpeg 必须

**日期**: 2026-12-08

**问题**: ffmpeg 是必须依赖还是可选？没有时可以用 Python 分片下载降级。

**决策**: ffmpeg **必须**。没有直接报错，不降级。

**原因**:
1. 用户需求明确 —— "全自动把它合成"
2. m3u8/HLS 加密视频（主流）必须 ffmpeg 解密
3. 分片 ts 文件在电视上不一定能直接播，MP4 兼容性最好
4. Python 纯代码下载 m3u8 只对未加密视频有用，价值不大
5. ffmpeg ~8MB，路由器 flash 不够可以装 U 盘 overlay

---

## ADR-003: 去掉 aria2

**日期**: 2026-12-08

**问题**: 直链下载用 aria2c（多线程）还是 Python 标准库？

**决策**: 去掉 aria2，直链统一用 Python `urllib.request` 下载。

**原因**:
1. m3u8 已经走 ffmpeg，aria2 只负责直链
2. Python 标准库够用，少一个依赖
3. aria2c 需要额外启动 daemon，增加复杂度
4. OpenWrt 上 aria2 包不是每个固件都有

---

## ADR-004: 用 LUCI 内嵌接口，不开独立端口

**日期**: 2026-12-08

**问题**: 后端 API 是跑独立 Python HTTP Server（比如 8899 端口）还是走 LUCI Lua 代理？

**决策**: 混合方案：
- Python 后端跑独立 HTTP Server（8899）—— 真正干活的
- LUCI Lua controller 做 API 代理 —— 浏览器只跟 LUCI 通信，不暴露额外端口
- LUCI 前端 JS 调 `/admin/services/videodownload/api/xxx`，Lua 转发到 `127.0.0.1:8899`

**原因**:
1. LUCI 已经有 uhttpd + 认证，安全
2. 不需要额外开放防火墙端口
3. Lua 写代理只需几行代码
4. Python 后端保持独立，可以单独测试/调试

---

## ADR-005: 源存储用 JSON 文件，不用 UCI

**日期**: 2026-12-08

**问题**: 99 个源的配置存哪里？UCI 还是 JSON 文件？

**决策**: 用 JSON 文件 `/etc/config/videodownload_sources.json`，UCI 只存基础设置（端口、路径、线程数）。

**原因**:
1. UCI 不适合存数组/列表
2. JSON 文件方便 TVBox 订阅导入（直接替换整个文件）
3. Python 原生支持 JSON 读写
4. 备份/恢复/迁移更方便

---

## ADR-006: IPK 手动打包，不用 OpenWrt SDK

**日期**: 2026-12-08

**问题**: ipk 怎么生成？在 OpenWrt SDK 里 make 还是手动 ar 打包？

**决策**: 手动用 `ar rcs` 打包，不依赖 OpenWrt SDK。

**原因**:
1. 全是脚本，没有编译的二进制
2. 架构 `all`，不需要交叉编译
3. 任何人都能打，不用装 SDK（几个 GB）
4. 调试方便，改完立即打

**手动打包流程**:
```
data.tar.gz   ← usr/ + etc/ (实际文件)
control.tar.gz ← DEBIAN/control + postinst + prerm
debian-binary  ← "2.0"
ar rcs xxx.ipk debian-binary control.tar.gz data.tar.gz
```

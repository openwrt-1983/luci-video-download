# 依赖说明

## 必须依赖

| 包 | 作用 | 缺了会怎样 |
|---|------|-----------|
| **python3-light** | 后端服务本体 | 整个后端跑不起来 |
| **python3-urllib** | HTTP 请求 (搜索/下载/导入订阅) | 所有网络功能挂掉 |
| **python3-uuid** | `import uuid` (生成任务 ID) | **后端直接崩溃起不来** (v3.2.1 补) |
| json / os / re / time 等 | Python 核心模块，随 python3-light 自带 | 不需要单独装 |
| **ffmpeg** | m3u8/HLS 下载+解密+合并+合成MP4 | 下不了任何 m3u8 视频 |
| **luci** | LUCI Web 界面 | 菜单可能不显示 |

**合计 ≈ 10-12MB**（主要是 ffmpeg）

> ⚠️ **v3.2.1 踩坑记录**：OpenWrt 把部分 Python 标准库拆成独立 ipk，`python3-light` **不含 uuid / urllib**。
> 注意：**json 是核心模块，随 python3-light 自带，没有也不需要 python3-json 这个包**（软件源里搜到的
> `python3-jsonpath-ng` / `python3-jsonschema` 是第三方库，不是它）。
> 后端第 17 行 `import uuid` 在缺包时直接 `ModuleNotFoundError` 崩溃，procd 陷入 crash loop，
> 8899 端口起不来，LuCI 顶部徽章因此永远显示"FFmpeg 未安装"（其实根本没读到检测结果）。
> 崩溃日志里 `import json`（第 15 行）是成功的，证明 json 无需单独装——只缺 uuid。
> 排查命令：`/usr/bin/video_downloader.py 8899 127.0.0.1 2>&1` 看首行报错；
> `logread | grep -i procd` 看 `crash loop N crashes`。
> 修复：`opkg install python3-uuid`。
> 官方依据：https://openwrt.org/packages/pkgdata/python3-uuid （uuid 是独立包，依赖 python3-light + libuuid1）
>
> ⚠️ **同类第二坑（2026-12-11）**：uuid 修好后后端又在**第 28 行**崩 `from concurrent.futures import ...`。
> `concurrent.futures` 同样是 python3-light 拆出去的模块，需独立包才能 import。
> **根治方案（已采用）**：不用它了——多源并发搜索改用标准库 `threading.Thread` 分批并发重写
> （threading 是核心模块，python3-light 自带）。后端从此**不再依赖 concurrent.futures**，
> 少一个拆分包就少一类崩溃。官方依据：OpenWrt `packages/lang/python/python3/Makefile`
> 中 `python3-light` 的 filespec 用 `PYTHON3_LIB_FILES_DEL` 剔除了大量标准库到独立子包。
>
> ⚠️ **同类第三坑（2026-12-11）**：前两个修好后，后端横幅能打印（FFmpeg ✅ 都显示正常），
> 但启动仍在 `HTTPServer(...)` 崩溃：`LookupError: unknown encoding: idna`
> （`socketserver.py:452 → http/server.py:139 → socket.py:793 getfqdn`）。
> 根因：标准 `HTTPServer.server_bind()` 内部调 `socket.getfqdn()`，而 idna 编解码器被
> OpenWrt 拆到 `python3-codecs` 包，`python3-light` 不含它。
> **根治方案（已采用）**：自定义 `SafeHTTPServer`，覆盖 `server_bind()`，跳过 `getfqdn()`，
> 直接用 host 当 server_name（仅用于 Server 响应头/日志，无功能影响）。后端从此不依赖 idna 编解码器。
> 官方依据：https://openwrt.org/packages/pkgdata/python3-light （python3-light 剔除 rarely used 库到独立包）
> **教训总结**：OpenWrt 精简 Python 拆包是系列坑（uuid→concurrent.futures→idna）。
> 根治靠减少 import / 绕开触发点，而非逐个补包。排查务必用前台直跑看首行 traceback 的**确切行号**。

---

## 为什么用 FFmpeg？

```
m3u8 链接进来
    ↓
FFmpeg 内部全自动:
  ├─ 下载 m3u8 播放列表
  ├─ 解析所有 ts 分片 URL
  ├─ 发现加密？自动下载 .key 文件
  ├─ 逐个下载 ts 分片 (自动重试)
  ├─ 解密每个分片 (AES-128)
  ├─ 按顺序合并所有分片
  └─ 封装成一个完整的 .mp4
    ↓
✅ 输出: 一个文件，可以直接扔给电视播放
```

**不用手动管理分片，FFmpeg 一条龙。**

关键参数：
```bash
ffmpeg -y
  -allowed_extensions ALL          # 允许读 .key 加密文件
  -protocol_whitelist file,http,https,tcp,tls,crypto   # 允许加密协议
  -threads 2                      # 线程数 (可配)
  -i https://xxx.m3u8            # 输入
  -c copy                         # 直接拷贝流, 不重编码 (极速)
  -bsf:a aac_adtstoasc            # 修复 AAC 音频格式兼容
  -movflags +faststart            # MP4 快速启动 (边下边播)
  output.mp4                      # 输出
```

---

## 为什么不用 aria2？

之前的版本用过 aria2c 做多线程，但：
1. m3u8/HLS 必须用 ffmpeg（aria2 不处理加密和合并）
2. 直链下载用 Python 标准库 `urllib.request` 就够了
3. 少一个依赖 = 更轻量

所以最终决定：**m3u8 走 ffmpeg，直链走 Python，去掉 aria2。**

---

## Python 依赖（全是标准库）

```
urllib.request    HTTP 请求
urllib.parse      URL 解析
json              订阅/源解析
os/os.path        文件操作
threading         下载任务线程 + 多源并发搜索 (v3.2.1 起, 替代 concurrent.futures)
subprocess        调用 ffmpeg
re                正则匹配
http.server       简单 HTTP API
time/uuid         杂项 (uuid 需 python3-uuid 包)
```

**不需要 pip install 任何东西。**

---

## 路由器 flash 紧张怎么办？

如果路由器 flash 只有 16MB：

```bash
# 把 ffmpeg 装到 U 盘/overlay
opkg install ffmpeg --dest /mnt/sda1

# 然后设置 PATH 让系统能找到
export PATH=/mnt/sda1/usr/bin:$PATH

# 或者让 init.d 脚本里 export
```

也可以用更精简的 ffmpeg 变体：
- `opkg install ffmpeg-mini` (~2MB，只带核心编解码)
- `opkg install ffmpeg-full` (~10MB，全功能)

**本项目只需要 `-c copy` (流拷贝)，mini 版足够。**

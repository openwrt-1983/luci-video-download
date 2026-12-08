# 版本记录

## v3.2.0 - 2026-12-08 (当前 Release)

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

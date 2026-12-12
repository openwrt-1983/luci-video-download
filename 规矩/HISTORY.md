# 项目历程

## 2026-12-08 Day 1

### 上午: 需求确认

用户初始需求模糊：
> "帮我做一个 OpenWrt 可以用的，支持 LUCI，输入电影/电视剧名字，下载整部到指定路径，设置线程之类的。"

参考项目：https://github.com/moecao/gushen-releases

### 第一轮 v1 (概念)

- Python + Flask 后端
- SQLite 数据库
- 用 requests 库

❌ 问题：OpenWrt 上 Flask + pip 装不上，太重。

---

### 第二轮 v2 方向修正

用户补充关键信息：**链接都是 m3u8 格式**。

决定：用 FFmpeg 处理 HLS/m3u8（核心能力）。

---

### 第三轮 v3.0 初版

- Python 后端（标准库，不用 Flask）
- aria2 多线程直链下载
- FFmpeg 处理 m3u8
- LUCI 界面 4 Tab

用户反馈：**ffmpeg 必须要！分片自动合成是核心功能，不是可选。**

---

### 第四轮 v3.1 尝试精简

- ffmpeg 降级为可选（有就用，没有 Python 纯代码下未加密 HLS）
- 去掉 aria2，直链也用 Python 标准库

用户反馈：**ffmpeg 是必须的，你是不是没写合成功能？**

---

### 第五轮 v3.2.0 最终定稿

- ffmpeg 设为**硬性必须**，缺了直接报错
- aria2 **彻底去掉**，直链统一 Python
- m3u8 → FFmpeg 全自动流水线（-c copy，-movflags +faststart）
- 依赖精简到：python3 + ffmpeg + luci

---

### 下午: 发布到 GitHub

| 步骤 | 结果 |
|------|------|
| 创建仓库 | ✅ openwrt-1983/luci-video-download |
| git init + push | ✅ 2477 行，8 files |
| 手动打包 ipk (ar rcs) | ✅ luci-video-download_3.2.0-1_all.ipk (25KB) |
| 创建 v3.2.0 Release | ✅ ID=473446703 |
| 上传 ipk asset | ✅ |
| 重命名 ipk 包名 | ✅ videodownload → luci-video-download |
| 清理旧 asset | ✅ |

---

## 关键经验总结

1. **先搞清楚 OpenWrt 环境**：pip 包装不上（flash 不够），必须用标准库
2. **ffmpeg 不是可选的**：m3u8 加密视频必须 ffmpeg 解密 + 合成
3. **aria2 没必要**：Python urllib 下载直链足够，少一个依赖少一个坑
4. **ipk 不用 SDK 也能打**：全脚本项目用 `ar rcs` + `tar` 就行
5. **包名 vs 内部路径分离**：ipk 叫 luci-video-download，内部 UCI/init.d 保持 videodownload，升级兼容
6. **LUCI 里只走内置路径**：/admin/services/videodownload/xxx，Lua controller 做代理，不暴露额外端口

# 用户提供播放源清单

阿龙 2026-12-11 提供，要求记住。这些是盒子迷 TVBox 订阅/分享地址。

| 名称 | 地址 | 实测类型 |
|------|------|----------|
| 禁止贩卖 | https://盒子迷.top/禁止贩卖 | 订阅 JSON (sites=29, 全 type=3 爬虫源) |
| 不良帅 | https://盒子迷.top/不良帅 | 网页 HTML (需在浏览器/TVBox 里打开) |
| 饭太硬 | https://盒子迷.top/饭太硬 | 网页 HTML |
| 潇洒 | https://盒子迷.top/潇洒 | 网页 HTML |
| 摸鱼 | https://盒子迷.top/摸鱼 | 网页 HTML |
| 肥猫 | https://盒子迷.top/肥猫 | 网页 HTML |

## 重要限制（实测 2026-12-11）
- 「禁止贩卖」地址直接返回 TVBox 订阅配置 JSON，但里面 sites 全是 `type=3`（爬虫/CSP 源），
  需要 JS 引擎 + spider，本后端纯 Python 只支持 `type=1` 标准 VOD JSON API →
  现有 `import_subscription` 会全部跳过，**导入后一个源都加不进去**。
- 其余 5 个地址返回 HTML 网页，不是订阅 JSON，也不能直接被后端当源导入。
- 结论：这些地址本项目**不能直接用作搜索源**。记在此处供日后参考/人工在 TVBox 端使用。
  如果阿龙要"项目里能搜的源"，需要另外提供 `?ac=list&wd={keyword}` 形式的 type=1 JSON API 地址。

## 本轮连带修复的 bug（2026-12-11）
1. 中文域名: `urllib` 不接受中文主机名 → 加 `_ascii_url()` 用 IDNA 转 punycode (http_get/post 都接上)。
2. 注释清理正则 `//[^\n]*\n` 误伤 URL 里的 `https://`, 把订阅 JSON 截断 → 改只匹配行首 `^\s*//`。
3. import_subscription 全跳过时 `sources` 未初始化 → `save_sources` 抛 UnboundLocalError,
   在循环前初始化 `sources = load_sources()`。

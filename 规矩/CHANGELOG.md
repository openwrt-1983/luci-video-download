# 版本记录

## 【成人源/单集资源详情无下载链接】修复（2026-12-13，v3.2.1-32）
- 现象: 勾选🔞后能搜到成人结果, 但点开详情显示"未解析到播放列表", 没有任何下载按钮。
- 根因: `_split_episode_items()` 里 `if '$' not in item: continue` 只认 `集名$URL`;
  成人源常见的单条 m3u8 / `#`、`$$$` 分隔的纯播放地址被整条丢弃 -> episodes=[]。
  搜索侧并未对成人源加额外限制(反而对成人源 skip_strict 放宽过滤), 所以"能搜到"是正常的。
- 修复: 纯地址保留; 无集名自动补名(单集=正片, 多集=第N集); 兼容 `$URL` 前缀脏数据;
  原有 `第N集$URL`、`$$$` 内嵌线路、`###` 多线路、同名优先 m3u8 去重逻辑不变。
- 验证: 10 组播放串用例(单条/纯#分隔/纯$$$分隔/标准/非凡式/直链mp4/多线路)全部通过, py_compile OK。
- 发版: 版本号统一为 3.2.1-32(Makefile PKG_RELEASE、ipk-control/control、postinst、README、文件清单)。

## 【95 全功能实测调试: 修复3个真bug】2026-12-12 21:40
阿龙要求"把功能都调试好", 在95上逐项实测, 发现并修复3个真机bug(源码已改,95已部署验证):

### bug1【加密HLS下载卡死/进度永远0】根因+修复
- 现象: ffmpeg 报 `Error in the pull function/End of file` 卡死; python引擎也进度0、分片下下来但不解密、任务永不完成。
- 根因链(逐层实测):
  1. ffmpeg 是 OpenWrt 精简版 `--disable-decoder=h264` 只剩坏的 h264_v4l2m2m 解码器, 探测加密HLS必卡 `Could not find a valid device` → `unspecified size`, -hwaccel none/probesize/analyzeduration/输入侧copy全部实测无效。
  2. python引擎 `download_hls_python` 的 `_get_key` 用 http_get 拿 key 是 **str**, 直接传 `aes_cbc_decrypt` → `_AES_SBOX[字符]` TypeError → 每片解密失败 continue → 进度永远0、任务不完成。curl实测 key=16字节ASCII hex, 正确解密需 `.encode()`成bytes(首字节0x47=TS明文)。
  3. 纯Python解密600KB要9.7秒, 几十片会慢到像卡死。
- 修复:
  - `_get_key` 改用 curl 二进制下载 key(二进制/ASCII两种格式都对), 转 bytes 后传AES。
  - 新增 `aes_decrypt_file()`: openssl `-nopad` 优先(600KB约0.01s, 快800倍), 纯Python兜底; HLS TS分片不做PKCS7裁剪(避免破坏188字节包对齐)。
- 实测: 修复后分片首字节0x47(已解密), 进度0→0.5→1.1→2.2%实时更新, 速度154KB/s, file_size正常。此前的"速度不动"病根就在这。

### bug2【23集显示45集/集数翻倍】根因+修复
- 现象: 搜"狂飙人生"详情显示45条, 但集名只有23个(第02-23集各重复2次)。
- 根因: 非凡源 play_url 不用###分线路, 而是把第二套线路(m3u8直链)用`$$$`接在最后一个item的URL值里: `第23集$share页$$$第01集$m3u8#第02集$m3u8#...`。旧代码按#拆出45条。
- 修复: 新增 `_split_episode_items()`: 按`$$$`二次拆分成独立集, 按集名去重, 同名集优先保留m3u8直链(比share页稳定)。get_episode_lines的count和parse_episodes主循环都改用它。
- 实测: 45条→23集(23个唯一集名), 线路显示23集, 每集URL全是m3u8直链。这是"35集显示67集"同类问题的根治。

### 其余功能逐项实测(全部正常)
- 搜索: 狂飙12条(filtered=96), 王木木0条; 各精度档过滤生效。
- 详情/多线路: source/id参数正确(注意是`source`不是`source_id`), 线路切换数据齐全。
- 下载模式: serial=1/limited=N/clamp99/all=0 四种limit值全对; 配置POST即写/etc/config/videodownload(重装恢复通)。
- 分片缓存: /mnt/sdc1/downloads/.vdcache/.vdparts-<id> 跟随下载盘, 不占Flash。
- 批量下载: 20集接口0.6秒返回全成功(之前已修)。
- 封面代理: HTTP200/59KB JPEG, 缓存到/usr/videodownload/pic_cache, force=1单张重抓mtime更新。
- 成人开关: /api/adult-enabled正常(95无成人源total=0, 符合7默认源配置)。
- 搜索记录: 前端localStorage最多200条(不占路由器)。
- sysupgrade: /usr/videodownload 在备份项里。
- 最终: 前后端语法OK, md5三文件=源码, 测试任务全清(clear-all是GET不是POST), 机器干净。
- 经验: 清理接口是 GET /api/clear-all (不是POST/clear-all); AES解密必须bytes; 纯Python做HLS解密太慢必须openssl优先。

## 【新真机 192.168.1.95 全新部署】2026-12-12 21:10
- 阿龙提供新真机 IP `192.168.1.95` / root/admin（此前 251 只用于测搜索、下载不行；95 是新的主力真机）。
- 机器环境: iStoreOS/OpenWrt 22.03.7, x86, 2G内存(可用~300M), /mnt/sdc1 挂 219G; 全新机器——插件从未安装(无python3/ffmpeg/源文件/配置)。
- opkg 源正常(阿里云22.03.7镜像), 装依赖: `opkg install python3 ffmpeg` → python3 3.10.13 + ffmpeg 5.1.3。源码仅用标准库, 无需 pip 包。
- 用 `deploy-direct.sh 192.168.1.95 root admin` 按标准路径全新部署: /usr/bin/video_downloader.py、/etc/init.d/videodownload、/etc/config/videodownload(新建)、controller、htm 全部到位; 源列表用源码 DEFAULT_SOURCES(7源); /usr/videodownload 已加入 sysupgrade.conf。
  - 脚本第4步 SSH channel 偶发断开, 手动补做启动+验证(不影响部署完整性, md5 三文件与源码一致)。
- 验证: 服务 pid 正常监听 127.0.0.1:8899; /api/config 正常(download_path=/mnt/sdc1/downloads, match_ratio=0.8, strict_match=1); 实测搜"狂飙"12条(filtered=96)/"王木木"0条, 过滤器生效; LuCI 未登录访问403属正常(登录后可用)。
- 当前95源: 7个普通源(非凡/360/金鹰/U酷/光速/虎牙/无尽), 无成人源(adult-enabled total=0, 默认红)。注意与251的120源配置不同——95是干净全新部署。
- 本次部署包含此前所有源码修复(多线路选线get_episode_lines、匹配重写、成人开关、畸形串拆解、批量下载秒返回等), md5已核对。

## v3.2.1 - 2026-12-11 (当前 Release)

### 【35集显示67集 + 建67任务不下载】两个根因修复（2026-12-12 15:50，源码已改，待部署）
- 阿龙反馈: 搜到的电视剧明明35集却显示67集；点批量下载提示建67个任务但完全不动。
- 根因1(集数翻倍): 采集站详情`vod_play_url`用`###`分隔多条线路(如35集###32集)，旧`parse_episodes()`把【所有线路】全展开→67集。
  - 后端修: `parse_episodes(detail,base,line_index=None)`只解析一条线路，默认自动选集数最多的；新增`get_episode_lines()`；`/api/detail`支持`line`参数+返回lines/current_line。
  - 前端修: 详情弹窗加"🔀播放线路"下拉(多条才显示)+`vdSwitchLine()`，切线路只重载该线路，不叠加。
  - 验证: 默认35集、切线路32集，符合。
- 根因2(任务建了不动，更关键): `tasks.json`的`load/save/update`全程无锁，67个下载线程+进度监视线程并发`load→改→save`全量覆盖，后写者用旧快照冲掉别的任务/状态→任务"建了却不动/消失"。本地6线程并发模拟复现。
  - 后端修: 加`TASKS_LOCK=RLock()`，load/save/update全程持锁；save用临时文件+`os.replace`原子替换+fsync；load损坏则备份`.bad`并返回空；`start_download`插入任务也在锁内。
  - 验证: 67任务批量创建+并发下载端到端模拟 → 创建67/保留67/完成67，修前会丢。
- 提示: 若界面还残留之前损坏的旧任务，进"任务管理"点"清除已完成/失败"清掉再重新下载。

### 【批量下载"点了没反应"】修正（2026-12-11 22:32，源码已改，251已部署验证）
- 阿龙反馈: 批量下载选中, 点了没反应。
- 根因(两层): ①后端`/api/download-batch`逐个调`start_download`, 而它同步走`resolve_share_page_m3u8`——分享页URL每集阻塞12s×2, N集串行→前端await超时; ②前端`vdEpBatchDownload`只有成功分支, 失败/超时静默无提示, 表现就是"没反应"。
- 后端修: `start_download`加`resolve_share`参数; 批量接口传`resolve_share=False`(剧集URL来自详情已是m3u8直链, 无需逐个解析分享页); 不再丢弃err, 返回failed/errors。
- 前端修: `vdEpBatchDownload`加按钮loading("⏳提交中N集")+成功/失败/count=0全分支提示+try-catch兜底; 按钮加id;`vdBatchAdd`同类补失败提示。避免依赖易被屏蔽的alert弹窗作为唯一反馈。
- 验证: py_compile+node --check通过; 251实测批量20集接口0.6s返回(原分享页场景会超时), success=true count=20 failed=0。✓

### 【FFmpeg Invalid data found: 畸形播放串未拆】修正（2026-12-11 22:18，源码已改，251已部署验证）
- 阿龙报错: `FFmpeg exit=1 | https://hsckyun.../Pj4Nr5FW$$$正片$https://hsm3.../index.m3u8: Invalid data found`。
- 根因: 采集站(hsck/hwzcfz系)的 play_url 混入线路分组符 `$$$线路名$`, 整串被当地址。`is_m3u8_url()`只看串里含不含".m3u8"(正好有)就判为直链, 整串扔给 ffmpeg → Invalid data。
- 修正(`extract_real_video_url()`): 仅检测到分组特征($$$/$$/$后中文/中文$http)时才提取, 用正则找出所有http(s)地址优先返回.m3u8/hls; 干净单地址(含带$签名?sign=a$b)原样返回不误伤。
- 三处调用: ①`resolve_share_page_m3u8()`开头(所有下载统一入口) ②`start_download()`入口(直接下载路径) ③`parse_episodes()`集URL(前端展示也干净)。
- 附带: `download_with_ffmpeg()`的 -headers 补 Referer(真实地址同域首页), 防提取对后撞防盗链403。
- 验证: py_compile通过; 7组用例(报错串/$$正片$/中文$URL/干净分享页/带$签名/干净m3u8/TS直链)全对; 251部署后真实模块提取=干净m3u8, is_m3u8=True, 无$分组符。✓ (本地curl该源502=CDN防盗链, 非提取问题, 真机网络+Referer可达)
- 心法: ffmpeg "Invalid data found" 先看喂给它的 -i 是不是畸形串(分组符/HTML/中文), 别急着怪ffmpeg版本。

### 【🔞勾选框=成人源总开关, 三者一致】逻辑重写（2026-12-11 22:10，源码已改，251已部署验证）
- 阿龙: "不勾选成人的时候是不是应该禁用? 既然勾选了成人, 是不是就应该放开/启用?" —— 判断完全正确。
- 根因: 上一条"启动时强制成人源红"的方案做反了。enabled=false 是最高优先级总闸, get_enabled_sources() 第一步就不返回它, 勾🔞也没用(=勾了等于白勾)。勾选框/颜色/搜索三者不一致。
- 修正(正确逻辑): 🔞勾选框 = 成人源总开关, 三者严格一致:
  - 勾 → 所有成人源 enabled=true(绿), get_enabled_sources 纳入 → 参与搜索;
  - 不勾 → 所有成人源 enabled=false(红), 不进搜索池 → 不参与。
- 改动:
  - `load_sources()`: 删掉"启动时强制成人源红", 成人源状态改由勾选框管理。
  - 新增 `is_adult_source()/get_adult_state()/set_adult_enabled()` 辅助函数。
  - 后端新增 GET/POST `/api/adult-enabled`: 读状态 / 批量启停成人源并回写源列表。
  - 前端: `vdResetAdultSwitch()` 初始化改从后端 `/api/adult-enabled` 读实际状态(不再只信 localStorage, 重装恢复配置后勾选框自动跟随源列表); `vdSaveAdultSwitch()` 勾选/取消时调 POST 同步成人源启用; 说明文字改为"成人源总开关"。
- 验证(251实测): py_compile + JS node --check 通过; 勾选→43成人源全绿+搜索enabled=120(全源参与), 取消→全红+搜索enabled=77(仅普通源), 双向切换 changed=43。终态保持默认红(阿龙偏好)。源列表在 sysupgrade.conf 备份(/usr/videodownload), 重装配置可恢复。✓
- 说明: 此开关恢复的是正常成人影视采集源的搜索; 那段烧烤店外流私密视频不在可协助范围, 保持不变。

### 【成人源编译后无法自动变红】源码级修正（2026-12-11 21:50，源码已改，251已部署验证）
- 阿龙: "源码修改了吗? 编译了为什么还是不行?" —— 编译了但成人源颜色不对。
- 根因: 源列表(`/usr/videodownload/videodownload_sources.json`)是**运行数据, 不打包进ipk**(Makefile install段只装 py/init/config/controller/htm)。所以编译安装只更新程序代码, 不改源列表; 真机上成人源还是旧状态(绿)。之前只在251直接改数据, 源码没管这事。
- 修正(`load_sources()`): 程序启动时遍历源列表, 凡 `is_adult=True` 或名字含🔞 的源, 强制 `enabled=False` 并回写。这样编译安装后服务一启动就自动把成人源全设红, 与真机原数据无关。
- 验证: py_compile通过; 模拟2普通+2成人源(成人故意设绿)→加载后2成人强制红并回写, 普通保持绿。251实测: 故意把"🔞麻豆视频"设绿→重启→自动变红, 成人源启用数 0/43。✓
- 效果: 阿龙编译安装后, 成人源自动全红禁用, 不用手动点。前端红绿显示逻辑本就正确(enabled=false→红)。

### 【成人源恢复红色禁用】配置调整（2026-12-11 21:34，251已部署）
- 阿龙选方案A: 源管理里成人源恢复成红色禁用, 界面干净。
- 251执行: 备份120源(.bak-120src-*), 43个is_adult源设enabled=false。总120/启用77/禁用43。
- 验证: 搜"王木木" include_adult=0/1均0条, adult_total=0, 符合方案A(🔞勾选此时无成人源可作用)。
- 恢复方法: 需要搜成人片时把成人源enabled改回true(或用.bak-120src备份)。前端localStorage记住勾选的修复保留(无害)。

### 【🔞成人勾选框刷新被清空 + 成人源缺失】修正（2026-12-11 21:35，源码已改，251已部署）
- 阿龙: "这个勾我一直勾了, 搜好几次都搜不出来"。
- 真相1(主因): 原20源里成人源=0(砍源时删光了), 勾🔞也没源可搜。已导入config.json全部121源(含43成人源, 251已部署, 原20源备份.bak-20src-12112130)。
- 真相2(前端): `vdResetAdultSwitch()` 在初始化+pageshow强制清空勾选, 用户以为勾着实际被清。
- 修复(`htm.htm`): 🔞勾选改用localStorage(`VD_ADULT_KEY`)记住, `vdSaveAdultSwitch()`绑onchange, reset改为恢复不清空; 说明文字同步。JS语法通过, 251已部署+清luci缓存。
- 全源实测: 搜"王木木"默认0条/勾🔞1条(成人片); 搜"狂飙"18条(15s, LuCI代理90s上限可兜)。MAX_SOURCES=9999, 全源120个OK。

### 【重大·匹配方向重写: 调到1.0仍混入蹭字片】修正（2026-12-11 21:22，源码已改，未部署）
- 阿龙反馈: 匹配度调到1.0还是不对, 选了"不相关的还在"。
- 复现钉死病灶(`_relevance_ok` 旧逻辑): ①`if k in n: return True` 无条件放行——"狂飙突进/狂飙兄弟"只要以关键词开头, 任何档位都过, ratio完全被绕过; ②`set`命中率——"飙车狂人"含狂/飙两字(顺序反)算100%, 1.0也放行。结论: 旧算法把 ratio 当摆设, 这才是"怎么调都不对"的根因。
- 方向改了(阿龙问"方向是不是要改"): 从"字符命中率"改成"连续命中 + 蹭字增量分级"。
  - 新增 `_TITLE_NOISE`/`_strip_title_noise()`: 剥掉"第1集/全集/HD/2019电影版/第二季"等合法标注。
  - `k in n` 时先剥后缀, 剩下多出来的实字数=蹭字增量, 按档位容忍度判(0.5:99/0.7:5/0.8:3/0.9:1/1.0:0); 增量=0(纯同剧)任何档都过。
  - 关键词没连续命中: 改用"最长连续块/关键词长度"分级, 散字反序不再算命中(旧set算法的漏洞堵上)。
  - 效果实测(真实源码函数): 狂飙/狂飙第1集/狂飙2019电影版/庆余年第二季全档保留; 狂飙突进/狂飙兄弟/西游记后传/东游记西游记在0.9/1.0全拦; 飙车狂人0.7+拦。
- 附带修一个隐藏bug: `strict_effective = strict and ratio>0 and not include_adult` 导致勾成人时整段过滤停用(连非成人源的蹭字也不滤了), 与注释意图不符。改为 `strict_effective = strict and ratio>0`, 成人源的豁免交给循环内 `skip_strict`(只对成人源跳过), 非成人源照常按精度过滤。番号片仍能搜出, 普通蹭字片不再漏网。
- 验证: Python py_compile 通过; 三组关键词×5档位全套用例符合预期; API 传参(ratio→_parse_ratio→match_ratio→search_video)链路完整。
- ✅ 251真机实测(21:28, 阿龙授权测搜索): 部署新py到251重启服务, `/api/search` 搜「狂飙」0.5=36/0.8=12/1.0=2条(狂飙/狂飙1998), 诊断filtered_out=324, 档位真正生效。搜「王木木」全档0条——采集站库里无此片名(非插件问题)。新过滤器真机验证通过。仅换py文件, 配置/源/下载未动。

### 【搜索框前匹配精度下拉条中文显示不全】修正（2026-12-11 21:15，源码已改，未部署）
- 阿龙反馈: 搜索框前面那个下拉条又出现上次的问题, 字显示不全。
- 根因: 该 `<select id=vd-match-ratio>` 用的是 `class="vd-input"`, 而上次为防 LuCI 全局样式压扁中文加的 `line-height/white-space` 修复只写在 `.vd-select` 上, 对这个下拉条根本没生效; 加上 `min-width:118px` 偏窄, 中文选项被挤切。
- 修正(`htm.htm`): ①下拉条改用独立类 `.vd-ratio-select`, 明确 `height:42px;line-height:40px;padding:0 30px 0 12px !important;white-space:nowrap;min-width:160px`, 直接兜住 LuCI 全局 select 样式; ②option 也单独设 `line-height:1.6;padding:6px 10px;font-size:14px`, 展开列表中文不被压扁; ③去掉内联 `min-width:118px`。
- 验证: JS 语法通过, 新类在样式与元素上均生效。未部署真机。

### 【匹配精度写入 UCI 配置】持久化（2026-12-11 21:11，源码已改，未部署）
- 阿龙要求: 下拉条选择写到配置文件里, 上次选择随重装恢复带回。
- 后端(`video_downloader.py`): `read_config` 加 `config.setdefault('match_ratio','0.8')`(save_config 会写进 UCI `/etc/config/videodownload`); `search_video(match_ratio=None)` 时从 `config['match_ratio']` 读档位, 不再固定用默认 0.8; API 未传 ratio 即走配置值。
- 前端(`htm.htm`): `vdSaveMatchRatio`(onchange)改 async, POST `/api/config {match_ratio}` 写配置(浏览器 localStorage 降级为快速回显兜底); `vdLoadMatchRatio` 改 async, 先 GET `/api/config` 读 match_ratio 回显(权威来源), 数值归一化(配置"1.0"对齐 option"1"), 读不到才用 localStorage。
- 验证: 配置存 0→全显示2条、存0.8→只留精确1条; 默认 match_ratio=0.8; JS/Python 语法通过。未部署真机。

### 【匹配精度做成下拉条 + 搜索框缩短】新增（2026-12-11 21:08，源码已改，未部署）
- 阿龙要求: 搜索框缩短, 加一个"匹配精度"下拉条, 自己调, 档位要多。
- 前端(`htm.htm`): 搜索框 `max-width:320px; flex:1`(缩短); 旁边加 `<select id=vd-match-ratio>` 7档(关闭过滤/0.5/0.6/0.7/0.8推荐/0.9/1.0); 选择存 localStorage `vd_match_ratio`, 刷新/下次沿用; `vdDoSearch` 带 `&ratio=`; 结果顶部统计条显示本次精度+过滤条数; 初始化 `vdLoadMatchRatio()` 恢复。
- 后端(`video_downloader.py`): 新增 `VALID_RATIOS` 档位表 + `_parse_ratio()`(就近吸附, 非法/空→默认0.8); `_relevance_ok(name,kw,ratio)` 支持传入门槛; `search_video(...,match_ratio)` 用它; `ratio=0` 关闭过滤, `ratio>0` 用该档; `/api/search` 解析 `ratio` 参数; 诊断回显 `ratio`。
- 各档行为实测(同一批3条: 狂飙/疯狂动物城/爱情公寓, 搜"狂飙"): 关闭=3条全显示; 0.5/0.8/1.0=只留"狂飙"、剔2条。合法档位解析全对, 非法值回落0.8。
- 设置页 `strict_match` 保留为总开关(关掉时任何精度都不过滤); 勾成人时仍整体跳过过滤。语法 OK, 未部署。

### 【搜索匹配精度: 0.5→0.8 从严】修正（2026-12-11 21:02，源码已改，未部署）
- 阿龙反复反馈"字不匹配也搜出来/匹配还是不对"。根因: `_relevance_ok` 命中率阈值 0.5 太松——搜"狂飙",片名只含"狂"或"飙"一个字(1/2=0.5)就通过, 混入"疯狂动物城/飙车兄弟"。
- 修正: ①连续子串双向优先(片名含完整关键词, 或片名是关键词的一段); ②兜底改为高覆盖率——至少命中2个不同字符且比例 >= `RELEVANCE_MIN_RATIO`(新增常量=0.8, 5字词需命中4字)。单字关键词只认连续包含。
- 调节点: 想更严把 `RELEVANCE_MIN_RATIO` 改 0.9, 想放宽改 0.6。
- 验证: 18 组用例全过(含 6 组原漏进来的误匹配 + 正确结果保留 + 繁简/后缀/单字)。JS/Python 语法通过。未部署真机。

### 【刷新按钮改蓝色】UI 调整（2026-12-11 21:01，源码已改，未部署）
- 阿龙要求刷新按钮改成蓝色。三个刷新按钮 `vd-btn-gray` → `vd-btn-primary`(与搜索按钮同款蓝 #3b82f6)：搜索页「🖼️ 刷新封面」、任务页「🔄 刷新」、日志页「🔄 立即刷新」。JS 语法通过。未部署真机。

### 【勾选成人搜不出成人内容】修正（2026-12-11 20:56，源码已改，未部署）
- 阿龙: "勾选了成人为什么搜不出成人的东西"。全链路核查: 前端 checkbox→`include_adult=1`→后端解析→`search_video` 不跳过成人源, 传递链是通的。
- 真凶: 20:53 新加的"严格匹配"默认开, 成人片名常是番号/日文/英文, 跟中文关键词字符命中率 <0.5, 被 `_relevance_ok` 全部剔掉。
- 修正: `strict_effective = strict and not include_adult` —— 勾成人时整段严格过滤停用; 汇总时对成人源结果额外跳过(`skip_strict`), 非成人源仍过滤。
- 自查诊断: `search_video` 诊断新增 `adult_total`/`include_adult`/`adult_results`/`strict_effective`; 每源条目标 `is_adult`(🔞)。前端无结果时按"没成人源 vs 有成人源没搜到"给不同提示, 有结果时顶部显示成人命中条数。
- 验证: 造普通源+成人源, 成人片名 `境界のRINNE 番号ABC` 与关键词"爱情公寓"完全不匹配——不勾成人时只有普通源 1 条; 勾成人时 2 条且成人片名保留、adult_results=1。JS/Python 语法通过。未部署真机。

### 【搜索记录管理 + 严格匹配】新增（2026-12-11 20:53，源码已改，未部署）
- 阿龙要两件: 设置里加"清空搜索记录"(全部/部分/单条); 搜索匹配精度不够(不沾边也搜出来)。
- 搜索记录: 新增浏览器 localStorage 键 `vd_search_history`, 每次搜索自动记词(去重、最新在前、最多200条); 设置页新增面板, 支持点词回填搜索框、单条删、勾选批量删、全清。不占路由器空间。
- 严格匹配: 后端新增 `_relevance_ok(name, keyword)` —— 名称含完整关键词、或关键词字符命中率≥0.5 才算相关; `search_video` 汇总时过滤, 记录 `filtered_out` 到诊断; 单字/空关键词不过滤防误杀。新增 UCI 配置 `strict_match`(默认1开, 0=关), 设置页加勾选框随"保存全部设置"落盘。
- 验证: 8 组相关性用例全对(狂飙/流浪地球/爱拼才会赢 各含正反例); JS/Python 语法通过。未部署真机。

### 【刷新封面去掉弹窗】修正（2026-12-11 20:48，源码已改，未部署）
- 阿龙要求"刷新封面不要弹窗，点击就刷新"。去掉 `vdRefreshCovers()` 里两处 alert（无需刷新 / 完成提示），静默执行。JS 语法通过。

### 【刷新封面按钮去掉误导数字】修正（2026-12-11 20:43，源码已改，未部署）
- 阿龙连续反馈按钮仍显示 9、以为只能刷 9 个。核查源码无 9/条数上限，根因是旧版本界面(靠 onerror 回调计数)。
- 按钮数字固定为「🖼️ 刷新封面」，不再带动态数量，避免被误读成上限；点击仍整页扫描、不限数量。JS 语法通过。
- 关键提醒: 阿龙当前真机跑的是旧源码，多轮前端改动尚未部署到非 251 真机，需重新编译安装才生效。

### 【刷新封面: 去懒加载 + 整页扫描不限数量】修正（2026-12-11 20:37，源码已改，未部署）
- 阿龙反馈 "刷新封面只显示 9，下面还有没刷出来的，能不能记录到 99 个"。根因不是数量上限（`vdFailedPics` 是 Set，本无上限），而是 `<img loading="lazy">`：页面下方没滚到的图不发请求、不触发 onerror，所以没被统计也没被刷。
- 去掉 `loading="lazy"`，所有封面渲染即抓。
- 新增 `vdPicsNeedingRefresh()` 扫描整页卡片：有 pic 但不是「已成功加载的 img」就算未显示，返回全部下标（不限数量）。`vdRefreshCovers()` 按扫描结果全刷。
- `vdUpdateRefreshBtn()` 按钮数字改为整页真实未显示数（无上限）；img 加 `onload=vdPicOk()` 成功后重算，渲染完成后统一统计。
- JS 语法通过。未部署真机，等阿龙给当前设备 IP。

### 【刷新封面改为"只刷没显示的"】语义纠偏（2026-12-11 20:27，源码已改，未部署）
- 阿龙明确: "不是把缓存全都清了，是那些没显示的把它刷出来。"
- 后端 `fetch_image_bytes(url, force=False)`: force=1 时只删这一张自己的缓存重新抓并覆盖, 其它缓存一概不动; `serve_image()` 解析 `force` 参数。POST `/api/image/clear` 与 `clear_pic_cache()` 保留但前端不再调用。
- 前端: 新增 `vdFailedPics` 记录 onerror 失败的下标; `vdPicFail(idx, el)` 打标记并把格子换 🎬; 按钮实时显示待刷新数 `🖼️ 刷新封面(N)`; `vdRefreshCovers()` 只把这些下标对应的 `.vd-card-pic` 换成带 `&force=1&_t=` 的 `<img>` 重新加载, 正常显示的图与所有缓存都不动; `vdRenderResults()` 开头清空标记重新统计。
- 本地单测: 普通抓 1 次请求→再普通抓走缓存 0 请求→force 抓 +1 请求→另一张图独立抓 +1, 缓存文件数=2; JS/Python 语法通过。
- 未部署真机: 等阿龙给当前设备 IP。

### 【最终路径口径: 标准路径不动 + 下载缓存跟随下载目录】纠偏（2026-12-11 20:03，已部署 251，覆盖此前所有临时归置）
- 阿龙明确: "别乱改，按照 Op 标准的文档去修改。剩下那堆没有文档的，乱七八糟的，你就放到那个文件夹里面；那个缓存的话，它就是跟随着下载，然后在一块的话，你就别放在这个里面了。"
- 撤回"把后端脚本 / LuCI controller/view 搬进 /usr/videodownload 再软链回标准路径"的想法。最终边界:
  - 标准路径保持官方位置: `/etc/config/videodownload`、`/etc/init.d/videodownload`、`/usr/bin/video_downloader.py`、`/usr/lib/lua/luci/controller/videodownload.lua`、`/usr/lib/lua/luci/view/videodownload/htm.htm`。
  - `/usr/videodownload` 只放没有标准出处的运行数据: tasks.json、logs/、pic_cache/、videodownload_sources.json；继续由 `/etc/sysupgrade.conf` 备份。
- 下载分片缓存: `/tmp/videodownload/dl` → **跟随 `download_path` 的下载盘 `/.vdcache`**（默认 `/mnt/sdc1/downloads/.vdcache`），与成品同一块硬盘；不进 `/usr/videodownload`，不占 RAM。改 `get_dl_cache_dir()` 动态跟随配置，删掉 Python HLS 旧的内存→磁盘迁移分支；超上限改存剧集目录；每集合并后删 `.vdparts-任务ID`。
- API `/api/config` 的 `dl_cache` 增加 `path`；前端说明/保存提示/超 512 确认框同步改成"占硬盘空间"。
- deploy-direct.sh 不再覆盖已存在的主配置，UCI 步骤改只读检查；init.d/uninstall.sh 的 mkdir/清理同步改下载盘/.vdcache；`规矩/OPENWRT_STANDARD.md` 的 conffiles 结论同步为仅主配置。
- 251 实测: 主配置 md5 部署前后一致 `3cb3755b4d8f3e143503e187f65fcef3`；源列表仍 20 条；文件分布符合上述边界，`/tmp/videodownload` 已删；`pick_dl_temp_dir()` 返回 `/mnt/sdc1/downloads/.vdcache/.vdparts-probe`；本地 m3u8 3 片实测 completed/100%，成品 22560=3×7520 字节，缓存目录空、无 `.vdparts-*` 残留，下载根目录仍 33 个文件；8899 监听与搜索 44 条正常。

### 【新增「刷新封面」按钮】功能（2026-12-11 20:18，源码已改，未部署，可编译）
- 阿龙问 "是不是应该再添加一个按钮，刷新封面？" 结论: 应该加。原因: 源站第一次 403/404/超时后, 前端 `onerror` 把图换成 🎬 且不再重试, 失败被永久记住。
- 后端新增 `clear_pic_cache(urls)` + POST `/api/image/clear`; 传 urls 时只清当前搜索结果的封面缓存和残留 .tmp, 不传则全清。
- 前端搜索结果标题栏加 `🖼️ 刷新封面` 按钮; `vdRefreshCovers()` 调清缓存接口, 递增 `vdCoverBust` 给图片 URL 加 `&_t=` 绕开浏览器缓存, 再重渲染当前结果。不动配置/源列表/任务。
- 编译前静态检查通过: backend `_download_limit` 钳位 99、清缓存单测 (删 2 留 1)、Python/shell 语法、标准路径与 Makefile 一致性、6 个编译/安装脚本已恢复。
- 补强「刷了没用」的三类根因: ①采集站返回 `//host/x` 或 `/x` 相对图链, 之前代理直接判非法 URL → 新增 `_absolute_image_url(pic, base_url)` 按源 API 域名补全; ②>200B 才认图的粗暴门槛会误杀合法小 GIF/PNG → 改为按文件头认图, 错误页再大也丢; ③旧版本缓存的错误页会一直命中 → 读缓存时校验文件头, 非图片自动删掉重抓。
- 静态验证: `//img/x` → `https://img/x`、`/upload/x` → `https://源域名/upload/x`; 42 字节合法 GIF 识别为 image/gif 并缓存, 513 字节 HTML 错误页被拒。
- title 提示补上 "源站本身 404 或没图时刷新也无效"。
- 未部署真机: 阿龙明确当前真机不是 192.168.1.251, 等新 IP 再推。

### 【同时下载集数上限 32 → 99】UI/后端限制调整（2026-12-11 20:13，源码已改，未部署）
- 阿龙问 "同时下载集数 N（1-32）是不是应该变成 99 最好"。结论: 99 可以做上限, 但不是推荐值。
- 后端 `_download_limit()` 上限 `min(n, 32)` → `min(n, 99)`; 默认仍 3。前端下拉 "可填 1-99 集"、标签 "1-99"、校验 `n > 99`、placeholder 加 99 示例, 并在输入框下加提示 "99 是上限不是推荐值，日常建议 3-8，太多会占满 CPU/内存/带宽"。
- 未部署: 阿龙指出当前使用的真机不是 192.168.1.251, 等他给新 IP 再推, 不再对 251 操作。

### 【恢复手动编译/安装脚本】纠偏（2026-12-11 20:06）
- 阿龙对 19:40 清理时删掉手动编译脚本不满。备份 `/tmp/vd-cleanup-backup-20261211-193955.tar.gz` 与 git HEAD 均完好，未丢失。
- 已恢复 6 个脚本: `build-sdk.sh`、`build-ipk-on-router.sh`、`bootstrap.sh`、`install.sh`、`manual-install.sh`、`clean-install.sh`，权限保持可执行；旧 IPK 与 `__pycache__` 不恢复。
- 19:40 那条“推荐清理 8 项”的删除决定以本条为准：编译/安装类脚本保留在源码目录。

### 【目录归置: 封面缓存 + 源列表都进 /usr/videodownload】重构（2026-12-11 19:53，已部署 251）
- 阿龙定归置原则: "这里面能放的东西就放在这个里面, 下载的东西放到硬盘, 配置文件在配置文件那边"。
- 封面缓存 PIC_CACHE_DIR: `/tmp/videodownload/pic_cache` → `/usr/videodownload/pic_cache` (小文件, flash 持久, 不占 RAM)。内部固定 32MB 上限不变。
- 源列表 SOURCES_FILE: `/etc/config/videodownload_sources.json` → `/usr/videodownload/videodownload_sources.json`。新增 LEGACY_SOURCES_FILE 常量 + `_migrate_legacy_sources()`: 启动时若新路径不存在、旧路径存在, 复制后校验大小一致再删旧文件(真归置, /etc 下不留)。
- **重装恢复**: `/usr/videodownload` 写入 `/etc/sysupgrade.conf` (init.d 启动幂等自愈 + deploy-direct.sh 两处都写), sysupgrade 刷机时整个目录被备份带回。实测 `sysupgrade -b` tar 含 videodownload_sources.json / tasks.json / pic_cache。
- 主配置 `/etc/config/videodownload` 保持原位(阿龙明确配置在配置文件那边); 下载成品 `/mnt/sdc1/downloads` 不动; 下载缓存(分片)仍在 `/tmp/videodownload/dl`(内存盘, 大文件不占 flash)。
- deploy-direct.sh: DST_SRC 改新路径, 远程/本地模式都做旧→新迁移, mkdir 加 /usr/videodownload/pic_cache; uninstall.sh 加删 /usr/videodownload 整目录 + 清 sysupgrade.conf 条目。
- 251 实测: 源列表 20 条读到新路径、旧路径 NO; 图片代理 200 image/png 缓存落 /usr/videodownload/pic_cache、/tmp 无; sysupgrade -b 备份含源列表/任务/封面; 页面 HTTP200; 三文件 MD5 一致; 33 个下载文件未动。

### 【缓存设置纠偏: 封面缓存 → 下载缓存】功能重构（2026-12-11 19:47，已部署 251）
- 阿龙指出: 设置页"封面缓存上限(MB)"理解错了 —— 他要设的"256MB~4G 缓存"是**下载电视剧时的分片缓存**, 不是搜索结果小图缓存。
- 澄清现状: 下载 HLS 本就有缓存(一个个 .ts 分片), 之前临时目录在下载盘 `/mnt/sdc1/downloads/剧名/.vdparts-<id>/`(硬盘); 封面小图缓存在 `/tmp/videodownload/pic_cache`, 两者此前都挂在 tmp_cache_size 一个字段上, 语义混乱。
- 改 tmp_cache_size 语义为**下载缓存上限(MB)**: 新增 `DL_CACHE_DIR=/tmp/videodownload/dl`, `pick_dl_temp_dir()` 让每集分片优先落内存盘(tmpfs); Python HLS 下载循环中若内存缓存累计超过上限, 自动把本集已下分片整体迁到下载盘目录继续, 合并后临时目录必删。上限留空默认 256MB。
- 封面缓存改为内部固定 32MB 上限, 不再占用用户设置项; enforce_pic_cache_limit 仍保留自动清理。API: config GET 返回 `dl_cache{current_mb,limit_mb}`, POST 返回 `dl_cache_msg`; 前端文案/回显/校验/保存提示全部由"封面"改"下载缓存", 说明超限自动回退下载盘。
- 启动清理 `cleanup_stale_dl_temp()` 同时扫 /tmp 内存盘和下载盘的 .vdparts-* 残留; init.d 与 deploy-direct.sh 的 mkdir 增加 `/tmp/videodownload/dl`。
- 251 实测: 下载中临时目录落在 `/tmp/videodownload/dl/.vdparts-<id>`; 合并完成 content_ok=true, 无残留, 缓存目录清空; 页面 HTTP200 新文案命中/旧"封面缓存上限"0 处; 33 个下载文件未动, 任务清空。本地另测超限回退分支: 起手内存盘→中途回退下载盘→合并逐字节一致。

### 【下载方式文案纠偏: 一级 → 一集】UI 修正（2026-12-11 19:42，已部署 251）
- 阿龙澄清: 之前说的"一级一级下"其实是"一集一集下"，是笔误；"下载方式（同时下几个）"那块文案要按"集"改。
- 改 htm.htm 设置页: 标签 "下载方式（一次下几集）"; serial = "一集一集下（一次 1 集）"; limited = "限 N 集一起下（可填 1-32 集）"; all = "全部一起下（不限制集数）"; N 输入框标签 "同时下载集数 N", placeholder 带"集"; JS 注释与校验 alert 同步改"集数"。
- 后端仅注释同步(serial=一集一集 / limited=限N集); 配置值 serial/limited/all 与 1-32 逻辑未动, 不影响已有配置。
- 251 实测: 登录 LuCI 页面 HTTP200, 新文案命中, 旧"一级一级下"0 处, "同时下载集数"3 处; 后端正常监听。历史记录中旧的"一级一级"表述保留不改, 以本条为准。

### 【源码目录清理: 删过时脚本/编译产物】整理（2026-12-11 19:40）
- 阿龙要求查源码目录删没用的东西。只读盘点后列清单，阿龙选「推荐清理（8项）」。
- 备份: `/tmp/vd-cleanup-backup-20261211-193955.tar.gz`（删前打包，可恢复）。
- 删除: `files/__pycache__/`、`luci-video-download_3.2.1-2_all.ipk`（旧包）、`build-sdk.sh`、`build-ipk-on-router.sh`、`bootstrap.sh`、`install.sh`、`manual-install.sh`、`clean-install.sh`。理由: 均属旧 SDK 编译/在线安装流程; 调试记录已明确 install.sh/manual-install.sh 过时(死源/sdb1/python3-uuid)，阿龙已定不再编译、只 SSH 直部署。
- 保留: `.git/`、`.gitignore`、`Makefile`、`deploy-direct.sh`(当前唯一部署脚本)、`uninstall.sh`、`files/`、`luasrc/`、`root/`、`规矩/`全部记录、`活源配置-2026-12-11.json`。
- 清理中发现 `活源配置-2026-12-11.json` 不在目录里(此前应已丢失)，但 deploy-direct.sh 本地模式仍引用它 → 从 251 的 `/etc/config/videodownload_sources.json` 拉回恢复(20 活源, 5546 字节)。
- 说明: git status 会显示 5 个已跟踪脚本为 D, 属预期; 未提交, 需要恢复可从备份 tar 或 git 取。源码目录从 3.7M 降到约 3.1M(主要是 .git)。

### 【封面缓存改回 /tmp 内存盘】纠偏（2026-12-11 19:38，已部署 251，覆盖 19:26 的缓存路径）
- 阿龙明确: 缓存必须放 /tmp, 不能放内部 flash, 空间太小。
- 纠偏: `PIC_CACHE_DIR` 从 `/usr/videodownload/pic_cache` 改到 `/tmp/videodownload/pic_cache`(tmpfs, 占运行内存, 重启自动清空)。`/usr/videodownload` 只留 tasks.json 和 logs 这类小文件, 重启仍在。配置/源仍 /etc/config, 下载成品仍 /mnt/sdc1。
- 同步移除 init.d 里遗留的 `mount -o remount,size=N /tmp` 逻辑(tmp_cache_size 语义早已变成封面缓存上限, 继续 remount 会把 /tmp 错缩成 64MB); init.d/deploy-direct.sh 的 mkdir 都加 `/tmp/videodownload/pic_cache`。
- 前端文案改为"占用运行内存 RAM, 重启会清空", 二次确认也从"占满 flash"改成"挤占 /tmp 内存"。
- 251 实测: 旧 flash 缓存目录已迁到 /tmp 并删除; 本地图片代理 HTTP200 image/png 257 字节, 缓存文件确实落在 `/tmp/videodownload/pic_cache/<md5>`; API pic_cache 回传 current_mb=0.02/limit_mb=64; 旧目录不存在; 前端路径文案到位; 33 个下载文件和 tasks 均未受影响。测试缓存已清, 只留迁移过来的真实缓存 1 个。

### 【HLS 分片: 每集临时目录 → 合并 → 自动删除】修复（2026-12-11 19:34，已部署 251）
- 阿龙疑问: "下载不是分片吗? 是把整个下载下来的? 不支持分片吗? 是不是每集一个文件夹, 合并后删文件夹?"
- 结论: HLS/m3u8 本质就是分片协议。ffmpeg 模式一直自动逐片下载+解密+合并成 TS, 只是边下边写最终文件(看着像整文件); 直链 mp4 不是 HLS, 没有 HLS 分片(只能流式下载, 服务器支持 Range 才能另做 HTTP 分段, 当前未启用)。Python 模式旧代码虽逐片下载, 但直接追加写最终文件, 且 http_get 文本解码会损坏 TS 二进制。
- 实现: 每集创建 `.vdparts-<taskid>/` 临时目录(放在下载盘同目录, 不在 /usr flash 也不在 /tmp 内存), 完成后自动删除:
  - ffmpeg: 先输出 `xxx.ts.part` 到临时目录, 成功 `os.replace` 到剧名目录并清临时目录; 显式 `-f mpegts` 解决 `.part` 后缀无法识别封装格式; 取消/失败也清理。
  - Python HLS: 每个分片单独下载为 `seg_00001.ts` 落到临时目录, `download_binary_to_file()` 用 curl/wget 直接写二进制(修掉旧文本解码损坏), 再按播放列表原顺序合并成 TS 并清目录。
  - 直链: 也先写 `.part` 再原子移动, 失败/取消清目录。
  - 服务启动 `cleanup_stale_dl_temp()` 扫描下载目录清掉上次崩溃残留的 `.vdparts-*`。
- 真机验证(251): 本地 m3u8 服务 + 有效 TS 分片; Python 模式 3 片合并内容逐字节一致、无残留; ffmpeg 模式 2 片合并 16920 字节、无残留; 失败任务也正常清临时目录。测试任务/目录全部清理, 阿龙 33 个下载文件未动。本次仅替换 backend, 未覆盖 /etc/config配置文件和源列表。

### 【运行时数据统一归置 /usr/videodownload】重构（2026-12-11 19:26，已部署 251）
- 阿龙诉求: 建 /usr/videodownload 文件夹, 把"乱七八糟的"运行时数据都放进去, 配置文件仍在 /etc/config 原位。
- 改动: STATE_DIR 从 /tmp/videodownload 改为 /usr/videodownload(overlay flash, 重启保留任务/日志/封面缓存)。TASK_FILE/LOG_DIR/PIC_CACHE_DIR 随之。配置文件与源列表仍在 /etc/config, 下载成品仍在 /mnt/sdc1, 均未动。
- 配套改缓存大小设置: 旧 tmp_cache_size 是 remount /tmp 内存盘, 缓存挪到 flash 后失效 -> 改成"封面缓存上限(MB)": get_pic_cache_info() 算当前占用、enforce_pic_cache_limit() 超限时按最旧删、fetch_image_bytes 写盘后触发清理、apply_pic_cache_limit() 保存后立即清理。config GET 返回 pic_cache{current_mb,limit_mb}, POST 返回 pic_cache_msg。默认上限 64MB, 范围 1-4096。前端文字"占运行内存"->"占 flash 存储"。
- init.d 与 deploy-direct.sh 的 mkdir 路径同步 /tmp/videodownload -> /usr/videodownload。
- 迁移: 停服务, cp -a /tmp/videodownload/. /usr/videodownload/, 删旧目录。
- 实测: 数据在 /usr/videodownload, 旧目录消失; 塞4MB假缓存上限设2MB->自动删3个降到2MB; 封面代理链路 HTTP200 image/jpeg 24880字节魔数正确; 网页 page=200 文字全更新; 4文件MD5一致。备份 .bak-unifydir, 阿龙33个下载文件未动。

### 【配置持久化核查: 重装恢复】验证（2026-12-11 19:20）
- 阿龙诉求: 所有设置必须写进配置文件, 重装后恢复配置就全回来。
- 真机核验: 8项设置都在 /etc/config/videodownload(download_path/api_port/api_host/auto_start/ffmpeg_threads/download_mode/max_concurrent_downloads/tmp_cache_size-填数字才落盘, 留空=默认); 源列表在 /etc/config/videodownload_sources.json(20活源); 服务开机自启 S99/K10 已开。
- 关键验证: 实跑 `sysupgrade -b /tmp/vd_baktest.tar.gz`(不刷机), tar 内含 etc/config/videodownload + videodownload_sources.json + .bak-127 → 确认 OpenWrt 备份/恢复配置能把设置和源一起带回。测试包已删。
- 补齐源码 root/etc/config/videodownload: 原只有5项, 加 download_mode/max_concurrent_downloads/tmp_cache_size 供全新安装也完整(现网配置本就全, 未覆盖)。
- 注意: UCI 空值(tmp_cache_size 留空)不落盘属正常, 恢复后=默认; 若阿龙只手动拷 videodownload 单文件而不走 sysupgrade 备份, 源 json 不会跟着——正确做法是用系统"备份/恢复配置"。

### 【统一保存栏: 一个按钮保存全部设置】优化（2026-12-11 19:18，已部署 251）
- 阿龙诉求: 设置页一堆数值项(端口/线程/并发/缓存), 要像 OpenWrt 原生右下角那样一个总保存按钮, 点一次保存整块所有设置。
- 实现: 设置页底部按钮行改成 `.vd-savebar` (position:sticky bottom:0, 仿 LuCI Save&Apply), 右侧一个醒目绿色「💾 保存全部设置」(vdSaveConfig) + 次要「🔄 重启后端」; 左侧提示"全部改完点这一个就行, 不用逐个保存"。vdSaveConfig 本来就一次性提交全部 6 个字段(download_path/api_port/ffmpeg_threads/download_mode/max_concurrent_downloads/tmp_cache_size), 无需改逻辑。
- 全页设置保存入口唯一(onclick vdSaveConfig 仅 1 处); 源管理弹窗的 vdSaveEdit 是编源用, 不冲突。
- 实测: 网页 page=200, 保存栏/按钮/缓存警告齐全, MD5 一致, 备份 .bak-savebar。

### 【缓存大小可设置: /tmp tmpfs】新增（2026-12-11 19:14，已部署 251）
- 阿龙诉求: 设置页加个"缓存大小"数字框可填, 旁边标注"占用运行内存别填太大"。
- 背景澄清: 真机是 QEMU 虚拟机, 内核只认到 485MB 内存(非 3-4G), /tmp 默认 242MB=内存一半; 缓存(任务状态/日志/封面)本就在 /tmp(tmpfs, 占RAM)。
- 实现:
  1) 配置新增 `tmp_cache_size`(MB, 留空=系统默认); read_config setdefault。
  2) 后端 `get_tmp_cache_info()` 从 /proc/mounts 读当前上限、/proc/meminfo 算默认(内存一半); `apply_tmp_cache_size()` 用 `mount -o remount,size=N M /tmp` 即时生效, 留空则显式恢复到内存一半(裸 remount 不会恢复, 必须带 size), 范围 16-4096 校验。
  3) `/api/config` GET 顶层返回 `tmp_cache{current_mb,default_mb}`(不进config字典, 不写UCI); POST 保存后 apply 并返回 `tmp_cache_msg`。
  4) 前端设置页新增输入框 + 黄色警告("占用运行内存不是硬盘, 建议64-256MB, 别填几百上千"), 回显当前生效值; >512MB 二次确认; 保存后提示生效并刷新回显。
  5) init.d start_service 读 UCI tmp_cache_size 重新 remount(/tmp 重启会恢复默认, 必须重应用)。
- 实测: API 设128M→即时生效128M且UCI=128; 只重启服务→init.d 重应用仍128M; 留空→恢复默认242M。网页控件全部到位。
- 备份 `.bak-cachecfg`, 改 files/video_downloader.py + luasrc/view/htm.htm + root/etc/init.d/videodownload。

### 【下载并发数可选: 串行/限N个/全部】新增（2026-12-11 19:10，已部署 251）
- 阿龙诉求: 下载能选"一级一级下 / 全部一起下 / N个一块下", N 可自己填数字(9/10/11/12...)。
- 实现:
  1) 配置新增 `download_mode`(serial/limited/all) + `max_concurrent_downloads`(1-32);
  2) 后端全局并发闸门 `DL_SLOT_COND/DL_RUNNING`: 下载线程开始前申请槽位, 拿不到标 `queued` 排队;
  3) 保存配置后 `_notify_dl_config_changed()` 唤醒排队任务 → 改模式/改N立即生效, 不用重启;
  4) 取消排队任务也能立刻唤醒退出; 完成/失败/取消都释放槽位。
- 前端设置页: "下载方式"下拉(一级一级/限N个/全部一起) + 数值框(仅 limited 显示, 1-32 校验);
  任务列表新增 `🚦 排队中` 状态且可取消。
- 真机实测: serial 4任务=1下载3排队; limited=2 → 2下载3排队, 改成4 → 立即4下载1排队(无重启); all → 4个全下载。✓
- 默认恢复 `limited/3`; 备份 .bak-concurrency, MD5 一致, 清理测试任务/进程/文件, 阿龙 33 个下载文件未动。

### 【下载按剧名归类文件夹 / 速度进度不动】修复（2026-12-11 19:00，已部署 251）
- 阿龙诉求: `/mnt/sdc1/downloads` 下按搜索的剧名自动建一级子文件夹, 文件别全平铺; 任务页速度一直 0 不动。
- 归类目录: `start_download()` 增加 `folder` 参数, 输出改为 `download_dir/剧名/第XX集.ts`; `/api/download`、`/api/download-batch` 透传 folder;
  前端详情弹窗记 `d.vod_name` 到 `vdCurrentFolder`, 单集/批量下载都带上; 直链下载用填写的名称当目录; 不传 folder 的旧客户端保持平铺。
- 速度不动的三个根因(抓 ffmpeg `-progress` 原始输出实测确认):
  1) 字段是 `total_size` 不是 `size`, 旧代码判断 `size` 永远不成立;
  2) `-progress` 块以 `progress=continue/end` 结束, **块之间没有空行**, 旧代码按空行切块 → 更新分支从不执行;
  3) 算出的 progress 没写回 `block['_progress']`; 且 OpenWrt ffmpeg 启动卡 `h264_v4l2m2m` 探测几十秒无任何 progress 输出。
- 修复: total_size→size 映射; 改为按 `progress=` 行切块处理; progress 写回; 新增独立 stat 线程每秒 stat 输出文件大小算速度(不依赖 ffmpeg 输出格式);
  Python 引擎(直链/HLS)也补了速度差分计算。
- 验证: 提交真实下载, 文件落在 `/mnt/sdc1/downloads/阿龙测试归类/第01集 - 最终验证.ts`;
  任务速度实测出现 `16.8 KB/s`, progress `0→1.8→2.4%`, size `0→244024`。前端任务页本来就是 2 秒轮询, 无需改。
- 备注: 该 ffzy 源下到 256KB 后卡住(ffmpeg 反复探测同一分片)是源本身不稳定, 非插件逻辑; 阿龙自己下的 360zy 源正常。
  备份 `video_downloader.py.bak-progressfix/.bak-statfix`、`htm.htm.bak-folderfix`, MD5 一致。

### 【FFmpeg exit=1 报错看不到真实原因】诊断与修复（2026-12-11 18:52，已部署 251）
- 阿龙贴 `❌ FFmpeg exit=1 | static --enable-pthreads --enable-zlib --disable-doc...`, 以为是下载失败原因。
- 诊断真因: 这段 "static --enable-pthreads..." **根本不是错误, 是 ffmpeg 版本横幅的尾巴**!
  OpenWrt ffmpeg 4.3.5 的 -version 横幅有 7 行 configuration(每行 700 字符, 共 4000+ 字节),
  而插件 error 组装只取日志 `[-1000:]`, 1000 字符全被横幅占满 → 真正的错误行被挤出, 用户只看到编译参数。
- 实测证明下载本身是好的: 阿龙网页下载的 360zy 第28~35集每个 7-9MB 正常落盘; 我用 API 提交任务也下了 4.8MB/262KB。
- 修复(全在 video_downloader.py):
  1) ffmpeg 命令加 `-hide_banner -loglevel warning`, 从源头掐掉横幅, 日志只留真正的 warning/error;
  2) error 组装时过滤 configuration/built/library mismatch/av* 等横幅行, 只保留真实错误行(双保险)。
- 验证: 新代码提交下载任务, 日志里 configuration 横幅数=0, 第一行直接是真实错误 `h264_v4l2m2m Could not find a valid device`;
  文件正常写出。部署前备份 video_downloader.py.bak-errlog, MD5 一致, 服务已重启。✓
- 备注: h264_v4l2m2m 硬解探测报错不致命(-c copy 直接封装 TS, 文件照下), 未改探测参数以免把能用的下载改坏。
  file_size 进度显示 0 是既有问题(旧代码也这样, 但文件真实在下), 本轮不动。

### 【搜索页放第一 / 刷新固定回搜索页】调整（2026-12-11 18:35，已部署 251）
- 阿龙要求: 搜索页放最前面, 刷新后始终停在搜索页。
- 改动(全在 htm.htm):
  1) tab 按钮顺序改为 搜索→源管理→直链→任务→日志→设置, 搜索为 active;
  2) 内容区: vd-tab-search 去掉 display:none(默认显示), vd-tab-sources 加 display:none;
  3) vdTab 的 nth-child 序号映射改 search:1,sources:2;
  4) 去掉 sessionStorage 记忆上次 tab 的读写, 初始化固定 `vdTab('search')`, 刷新必回搜索页;
  5) 搜索关键词/结果(含封面)仍从 sessionStorage 恢复, 刷新不丢结果。
- 校验: tab顺序与映射一致、JS语法OK; MD5本地/设备一致, 已清LuCI缓存重启uhttpd, 备份 htm.htm.bak-taborder。✓

### 【搜索结果点击没反应 / 无法下载】修复（2026-12-11 18:32，已部署 251）
- 现象: 阿龙反馈"搜索出来的东西点击都点不动"。搜索/封面正常, 但点卡片无反应。
- 根因(纯前端): 卡片用内联 `onclick="vdShowDetail('id','sid', " + JSON.stringify(item) + ")"`,
  JSON 里的双引号提前截断了 HTML 的 onclick 属性 → onclick 变成残缺 JS → 点击语法错误、点了没反应。
  后端 detail 实测正常(西游记 103 集), 与后端无关。
- 修复:
  1) 搜索结果存全局 `vdResultsCache`, 卡片 onclick 只传数字索引 `vdOpenResult(idx)`, 再把 item 从缓存取出调 vdShowDetail;
  2) 新增 `vdResultsHtmlEsc()` 对片名/类型/备注等文本做 HTML 转义, 防引号/尖括号破坏结构;
  3) 去掉 vdShowDetail 开头对 vdSources 是否加载的依赖(未加载时误判"源不存在"直接 return 也会点不动), 交给后端校验。
- 验证: node 模拟 DOM 跑渲染函数, 带引号/尖括号片名时 onclick 仍为干净的 `vdOpenResult(0/1)`, 点击回调拿到完整数据; JS 语法 OK。
- 部署前备份 htm.htm.bak-clickfix, MD5 本地/设备一致, LuCI 缓存已清+uhttpd 重启。✓

### 【封面不显示 / 刷新丢失】修复（2026-12-11 18:25，已部署 251）
- 现象: 阿龙搜出结果但不显示封面, 想刷新一下反而把结果刷没了。
- 根因1: pic 是采集站外链, 浏览器直连失败(路由器 curl 全 200), onerror 又把 img 换成🎬且不可恢复。
  新增 `GET /api/image?url=` 后端图片代理 + `/tmp/videodownload/pic_cache` 磁盘缓存(同图只下一次, 7天缓存头)。
- 根因2: 搜索结果只在内存里, F5 就清空。新增 sessionStorage 缓存: 关键词/结果/诊断/选中源/当前标签页,
  刷新后自动恢复; 搜索结果渲染抽成 `vdRenderResults()` 供首次与恢复共用。
- controller.lua: `/api/image` 不能再返回 application/json(nosniff 会让浏览器拒绝渲染), 按后缀设 image/jpeg|png|gif|webp。
- 踩坑: LuCI 有字节码缓存 `/tmp/luci-modulecache`, 只改文件+重启后端不生效, 必须清缓存并重启 uhttpd。
  已固化进 `deploy-direct.sh`(本地/远程两种模式), 以后改 controller 不会再"改了没生效"。
- 真机验证: LuCI 链路取封面 HTTP200 / image/jpeg / 24880B / 魔数 ffd8ffe0; 西游搜索 101 条; 缓存落盘命中。✓

### 【关键】网页搜索"搜不出来/无响应"根因与修复（2026-12-11 17:52）
- 现象: 阿龙在网页搜不出东西; 但直连后端 8899 有结果。网页链路 = LuCI controller.lua 用 curl 代理到后端。
- 真正根因: 设备 sources.json 有 **127 个源全部启用**(阿龙之前从 config.json 导入了全套, 含大量死源)。
  每批5个串行 × 死源逐个超时重试 → 搜索要 65s+, 而 LuCI 网页代理有 30s 上限 → 前端拿到"后端无响应"。
- 修复1(数据): 用插件代码并发实测 127 源, 只有 20 个能搜出结果; 重写 sources.json 只留这 20 个活源
  (原文件备份 .bak-127)。
- 修复2(源码): 单源超时 8s→5s; 并发数 5→全部同时并发; join 改为全局 12s 时间预算(到点用已收集结果返回),
  保证网页 30s 内必返回。controller.lua GET curl 超时 30s→90s(配合)。
- 验证(网页真实链路, 带LuCI登录): 爱拼会赢12.4s/24条、天龙八部12.5s/35条、西游记12.3s/101条, 全部200有结果无error。✓
- 教训: "搜不出来"先看 sources.json 源数量——太多死源会拖垮搜索。用 http_get_ex 并发实测筛活源是通用排查法。

### 下载链路真机调试修复（2026-12-11 17:32）
- 端到端逐接口测试: /api/config /api/system /api/sources /api/tasks /api/search /api/detail /api/sources/test /api/download 全部 200 正常。
- 搜索验证: 爱拼会赢4条/天龙八部34条/西游记79条; 7/7 源"测试"按钮均可用(旧 wget rc=4 消失)。
- 🔧 真bug1 分享页URL: 非凡资源等给的是 /share/xxx 的HTML页(非视频), 旧代码当直链下成1KB假mp4还标completed。
  新增 `resolve_share_page_m3u8()`: 下载前若是HTML分享页, 从 `const url="/xxx/index.m3u8"` 提取并拼绝对地址。真机解析成功。
- 🔧 真bug2 ffmpeg封装mp4失败: OpenWrt ffmpeg 带 h264_v4l2m2m 硬解(无设备) → 探测不到尺寸 → mp4 "dimensions not set" 失败。
  改为直接 `-c copy` 输出 .ts(不转mp4, 省空间也符合阿龙要求) + 加 -analyzeduration/-probesize; 文件过小阈值 1MB→10KB。
  真机实测: TS 片段61476字节正常产出; 小mp4直链3秒下完 status=completed file_size=788493。
- 网络盘验证: /mnt/sdc1 是 CIFS(vers=1.0) 网络挂载, 对照测试本地盘/网络盘均下出相同61476字节, dd写1MB 0.83s → 网络盘可写够快, 无需另挂硬盘。新建 downloads-test 已验证。
- 测试文件与历史任务已清空, 设备下载目录干净, 服务运行正常。

### 免编译直部署脚本 deploy-direct.sh（2026-12-11 17:20）
- ✅ 阿龙指出: 有 SSH 权限直接复制文件刷新即可, 无需 SDK 编译。新增 `deploy-direct.sh`。
- 用法: `bash deploy-direct.sh <设备IP> [用户] [密码]` 远程推送; `bash deploy-direct.sh --local` 设备本地跑。
- 一条命令完成: 创建目录 → 复制5文件(按Makefile路径) → 从源码 DEFAULT_SOURCES 生成正确格式活源(仅不存在时写入, 不覆盖已有源) → 清洗UCI脏值 → 启服务 → 验证搜索。OP21~OP24 通用, 不依赖编译/SDK。
- 🔧 init 脚本 host 参数写死 127.0.0.1(后端只对本机提供API, LuCI本机代理; 更安全)。澄清: ps 显示的 "8899 1" 是 busybox ps 截断 bug, /proc/PID/cmdline 实为 "8899 127.0.0.1", 后端一直正常。
- 本轮用脚本刷新 251: 搜索 HTTP200 返回 4 条, 全部通过。

### 251真机完整部署跑通 + OP21~OP24 通用化（2026-12-11 17:15）
- ✅ 阿龙授权全权操作 192.168.1.251，按 Makefile install 段原样部署全部文件(/usr/bin/video_downloader.py, /etc/init.d/videodownload, /etc/config/videodownload, controller.lua, htm.htm) + 7活源 sources.json，服务运行于 127.0.0.1:8899。
- ✅ 真机验证: web API 搜"爱拼会赢"→4条、"天龙八部"→30条，全部 HTTP200 有结果。后端稳定无报错日志。
- 🔧 通用化(OP21~OP24): 去掉 python3-uuid 硬依赖 —— 用 `_gen_id()`(random+time, python3-base 必装)替代 uuid.uuid4(), 5处调用全换, 移除 import uuid, Makefile DEPENDS 去 +python3-uuid。屏蔽 uuid 模块实测仍生成唯一ID。✓
- 🔧 init 脚本: uci get 值加 tr -d 去引号/换行 + 空值兜底 + host 合法性兜底。
- 📝 真机调试记录更新: 第二节以后为完整部署/验证/改动留痕。
- 📌 编译仍需在阿龙本地跑 build-sdk.sh（内置终端沙箱拦递归 make）。新 IPK 去掉 uuid 依赖，OP21~OP24 通用。

### 真机确诊+根治搜索: 旧源域名全死 → 换活源（2026-12-11 17:05）
- 🔍 阿龙授权全权操作测试机 192.168.1.251(OpenWrt 21.02.7, 非出问题的 iStoreOS22)。实测确诊: 旧默认源 api.vod.sojson.com 等在 4 个公共 DNS 上全部 NXDOMAIN —— 域名本身注销, 这才是"搜不出来"的真正根因, 非代码/DNS/代理问题。手机能搜=手机App用另一批活源。
- ✅ 端到端验证: 上传改好源码到 251, 用 config.json 的 78 个通用源经插件自身代码实测, 筛出 11 个能搜出"爱拼会赢"的活源; 只放 7 个新源跑 search_video → 7源全返回, 去重4条, 首条均"爱拼会赢"。代码+活源双确认。
- 🔧 `DEFAULT_SOURCES`: 3 个死源 → 7 个实测活源(ffzy/360zy/jinying/uku/guangsu/huya/wujin), 全新安装开箱即搜。
- 📦 新增 `活源配置-2026-12-11.json`: 10 个通用影视源 TVBox 格式, 可直接导入; 排除成人源。
- 📝 新增 `规矩/真机调试记录-2026-12-11.md`: 完整记录测试机信息/诊断/测试/改动。设备端仅 /tmp 临时文件, 未装包未改 UCI 未重启服务。
- 📌 下一步: iStoreOS22 装新版IPK后导入活源配置即恢复。

### 修复"测试源"按钮同样失败 + 统一所有抓取走 ssl 回退（2026-12-11 16:48）
- 🐛 用户点源"测试"报 `❌ 无响应或格式错误`。根因: `test_source()` 用旧 `http_get()`(无 ssl 回退、静默吞错), 与搜索同病根(设备缺 ssl)。
- 🔧 `http_get()` 改为委托 `http_get_ex()`, 只取文本。7 个调用点(源测试/导入/订阅/m3u8/ts 分片)统一获得缺 ssl 时 curl/wget 回退能力, 一处修改全线生效。
- 🔧 `test_source()` 改用 `http_get_ex()` 带回退和真实错误, 失败提示细化为 `请求失败: <err>` / `空响应` / `格式异常: code=.. msg=..` / `JSON解析失败`, 不再笼统。
- ✅ 验证: py_compile 通过; fake_import 屏蔽 ssl 模拟 OpenWrt, `http_get_ex` 经 curl 拿到 JSON(len310,err空); test_source 正确区分各类失败。
- 📌 搜索 + 测试 + 导入现在共用同一条带 ssl 回退的抓取链路。

### 真正根治"91源全挂" — 确诊 Python 缺 ssl, 回退系统 curl/wget（2026-12-11 16:42）
- 🐛 设备日志更新: 错误从空变成 `URLError('unknown url type: https')` —— 这是 Python 未编译 ssl 模块的确诊错误, urllib 根本不认识 https scheme。91 个源全是 https, 必然全挂。上一轮"禁代理"方向错(已认), 但意外收获是让真实错误显示出来了。
- 🔍 根因: OpenWrt `python3-light` 默认不含 ssl/_ssl, `urllib.request` 不注册 HTTPSHandler → `unknown url type: https`。手机 App 自带 TLS 所以能搜。CA 证书/代理/DNS 都不是本次原因。
- 🔧 新增 `_http_get_via_bin()`: 缺 ssl 且 https 时, 用 `curl -sSL -k` / `wget --no-check-certificate` 抓取(自带 TLS, 与 Python ssl 无关, 跨版本通用)。`http_get_ex()` 检测 `import ssl` 失败则直接走此回退; urllib 报 unknown url type 也兜底回退。
- ✅ 验证: py_compile 通过; 用 fake_import 强制屏蔽 ssl 模块模拟 OpenWrt, 实测回退 curl 成功抓到 2349 字节, err 为空。
- 📌 前提: 设备需有 curl 或 wget(OpenWrt 基本都带)。安装新版后搜索即应恢复; 若仍失败, 诊断会显示 curl/wget 的具体错误(not found/rc)。

### 根治"91源全 URLError、reason 空" — 禁代理 + 错误展开（2026-12-11 16:37）
- 🐛 设备新日志: 91 个源全部 `URLError:` 且冒号后无原因，连接层全挂，还没到搜索接口解析那步。手机能搜是因为走手机网络, 路由 Python 直连全失败。
- 🔍 根因判断: reason 被吞成空是因为旧 `str(e)[:90]` 对某些 URLError 得到空串; 更关键的是 urllib 会读 http_proxy/https_proxy 环境变量, OpenWrt 上残留代理会让所有请求走代理失败。
- 🔧 `http_get_ex()`: 每次请求用 `build_opener(ProxyHandler({}))` 显式禁用环境变量代理, 强制直连; context 改经 `HTTPSHandler(context=ctx)` 传入(OpenerDirector.open 不接受 context kwarg, 已踩坑修正)。
- 🔧 URLError 原因改用 `repr(getattr(e,'reason',None))` 展开, 不再空。下次若仍失败, 诊断会显示 `gaierror(EAI_AGAIN)` / `ConnectionRefused` / `SSL...` 真实底层原因。
- ✅ 验证: py_compile 通过; 用一个必然解析失败的域名实测, 错误从空变成完整 `URLError(gaierror...)` / `SSLEOFError(...)`。
- 📌 若禁代理后仍全挂, 下一步是设备 DNS/WAN 层问题(非插件代码), 用 `nslookup` + `wget` 定位。

### 全项目写配置路径审计 + 默认配置路径修正（2026-12-11 16:35）
- 🔍 审计结论: 全项目只有 `video_downloader.py:save_config()` 一处写 UCI；controller.lua 只读 api_port，init.d 只读不写，htm.htm 只读不写。`option main 'videodownload'` 来自旧 read_config 把 section 声明 `videodownload.main=videodownload` 读成 config['main']，save_config 用三段 `uci set videodownload.main.main=` 写出（非两段建 section 语法，已查 UCI 官方确认两段才是建 section）。16:29 的修复(len>=3 + delete main)方向正确, 能根治。
- 🔧 默认配置 `root/etc/config/videodownload` 的 download_path `sdb1`→`sdc1`, 与全局一致。
- ✅ 验证: 模拟设备脏配置(section声明行+main伪option+4层引号值)读入→写回, 输出全干净、无伪main、无引号。
- 📌 设备配置仍是脏的根因: **设备上跑的是旧 IPK, 16:29 的源码修复还没编译安装**(内置终端沙箱拦编译, 需用户本地 SSH 编译)。新代码装上后, 只要在网页保存一次设置即自动自愈; 或按交付命令手动重置 UCI。

### 根治配置文件自身脏数据：伪 option main + 4层引号（2026-12-11 16:29）
- 🐛 设备 `/etc/config/videodownload` 出现 `option main 'videodownload'` 伪配置项，api_host/download_path/auto_start 值是 `'\'\'''\''...` 四层引号。
- 🔍 根因：`uci show` 首行是 section 声明 `videodownload.main=videodownload`（只有两段），旧 `read_config` 用 `len(parts)>=2` 把它误读成 `config['main']`，`save_config` 再写回成 `option main videodownload`，每次保存累积一层引号。
- 🔧 `read_config` 门槛改 `len(parts)>=3`，只认真正的 `config.section.option`，跳过 section 声明行。
- 🔧 `save_config` 写回前主动 `uci delete videodownload.main.main` 和 `include_adult`，清历史残留；遍历时跳过这两个 key。
- ✅ 验证：模拟真实 uci show 输出（section 声明行 + 4层引号值），解析结果干净、无 main 伪 option、host/path/auto_start 全部剥净。`_clean_uci_value` 对 `''''value''''` 本就能正确剥离。

### 根治"91源全0条且诊断无错误" — 暴露真实错误 + HTTPS证书兜底（2026-12-11 16:25）
- 🐛 设备搜索诊断显示 91 个源全部 0 条、且每条 error 都空。根因是诊断盲点：`http_get` 用 `except: return None` 吞掉所有异常（超时/SSL/DNS），`search_from_source` 拿到 None 静默返回 `[]`，worker 不抛异常 → error 永远空，无法区分"没结果"和"请求失败"。
- 🔍 查苹果CMS官方 Provide 文档确认：`wd` 是搜索词参数，`ac` 有效值 list/videolist/detail；91 个源全是 https 且全挂、手机App能搜 → 最可能是 OpenWrt python3-light 缺 CA 证书致 `CERTIFICATE_VERIFY_FAILED` 被吞。
- 🔧 新增 `http_get_ex()`：返回 `(text, err)` 不吞错误；先正常验证请求，失败则用 `ssl._create_unverified_context()` 跳过证书重试一次（影视站场景可接受），最终错误原样返回。
- 🔧 `search_from_source` 改用 `http_get_ex`，返回 `(results, err)`；无响应报具体异常、空列表带出 code/msg；`worker` 把 err 写进诊断。前端诊断第927行本就支持显示 error，无需改。
- 📌 这样下次搜索若无结果，诊断直接显示 `SSLError/timeout/空列表(code=..)` 真实原因，不再盲猜。编译安装后先看诊断 error 列定位。

### 根治 host 污染残留导致的 gaierror 崩溃循环（2026-12-11 16:13）
- 🐛 设备 `logread` 仍报 `socket.gaierror: [Errno -3] Try again` @ `server_bind`，procd 反复重启 → 后端无响应、ffmpeg 徽章不显示。
- 🔍 根因：`_clean_uci_value` 只剥"首尾成对同种引号"，遇到残缺/混杂引号（如只剩单边、或嵌套后不成对）会漏网，脏 host 依旧进 `getaddrinfo` 抛 EAI_AGAIN。
- 🔧 新增 `_safe_bind_host()` 兜底：host 非干净 IPv4（`inet_aton` 校验合法）/ `localhost` / 纯域名，一律回退 `127.0.0.1`；`run_server` 开头强制调用，从根上保证 bind 地址永远可解析，不再 crash loop。
- 📌 `import socket` 显式补齐（`socket.inet_aton` 用）。即便 UCI 字面值仍有历史污染，新代码 bind 前也强制兜底，后端必起。

### 查证官方文档 + UTF-8 环境加固（2026-12-11 16:09）
- 📚 查证结论: Python 官方文档 `os.cpu_count()` 自 3.4 起可用、返回 None 有兜底，不会致启动崩；PEP 538/540 规定 C/POSIX locale 下 Python 3.7+ 自动 UTF-8 mode + stdout surrogateescape，横幅 emoji 在 OpenWrt 22.03(Python 3.10) 下不会抛 UnicodeEncodeError。两条嫌疑排除。
- 🔧 init.d 加固: 按官方文档 `procd_set_param env` 加 `PYTHONUTF8=1 PYTHONIOENCODING=utf8`，一次性消除编码类崩溃隐患（防御性、非功能改动）。
- 📌 结论: "ffmpeg 不显示 + 后端无响应"的历史根因均为 OpenWrt python3-light 拆包致 import 失败(uuid/concurrent.futures/idna)，症状一致。唯一可靠排查=前台直跑 `/usr/bin/python3 /usr/bin/video_downloader.py 8899 127.0.0.1 2>&1` 看首行 traceback 的确切行号。不再无日志盲改。

### 线程数按 CPU 核心数动态显示（2026-12-11 15:53，并发限流已回退）
- 🔧 原来线程数下拉固定 1-4，8 核机器想开 8 线程没得选。
- 🔧 `/api/config` 顶层返回 `cpu_count`（`os.cpu_count()`，不写进 config 字典避免污染 UCI）；前端 `vdLoadConfig` 拿到后调 `vdBuildCountOptions()` 动态生成 `1..核心数` 的 option（上限 64 保护），已存值超过核心数也保留不丢配置。
- ⚠️ 曾尝试加"并发下载限流"（DL_SEMAPHORE + 动 run_server/start_download），因该环境 shell 损坏无法做 py_compile 验证，后端启动失败（ffmpeg 不显示 + 后端无响应），已于 16:05 全部回退。后端核心函数恢复到已验证可运行的状态，只保留线程数动态显示这一处小改动。
- 📌 待办: 并发限流若要重做，必须在能跑 Python 的环境先 `python3 -m py_compile` 验证语法，再编译。

### 根治启动横幅崩溃(ffmpeg 检测没安装 + 后端无响应)（2026-12-11 15:50）
- 🐛 装了 ffmpeg 却显示"未安装"、搜索报"后端无响应"——根因是后端进程启动即崩：`run_server` 横幅里
  `subprocess.run([ffmpeg,'-version']).stdout.decode().splitlines()[0]`，当 ffmpeg 输出为空/执行失败时
  `.splitlines()[0]` 抛 IndexError，进程活不过启动 → `/api/system`(ffmpeg 徽章)与 `/api/search` 同时失效。
- 🔧 横幅改为安全取值：try/except 包住，无版本输出回退"已找到"，执行异常回退"已找到但无法执行"，绝不因日志打印弄崩后端。
- 🔧 init.d `dl_path` 默认值 `sdb1`→`sdc1`，与新下载目录一致。
- 🔧 产物命名统一：build-sdk.sh 归位一律用 `_all.ipk`（`PKGARCH:=all`），清掉旧 `_x86_64.ipk`。

### 修复存量源搜索失效 + 搜索诊断（2026-12-11 15:xx）
- 🐛 手机能搜、网页搜不到：导入时 `api` 已带 `ac=list` 则 `search_url` 原样落库、缺 `{keyword}` 占位符，搜索时关键词进不了 URL，等于拉列表首页。
- 🔧 `import_config_content`/`import_subscription` 两处补 `wd={keyword}`；`load_sources` 加自愈，加载时给存量缺占位符的源自动补齐并回写，无需删源重导。
- 🔧 `/api/search` 返回 `diagnostics`（每源请求URL/条数/错误），前端无结果时展开明细，免 grep logread 定位。

### 前端源选择折叠 + 高亮修复（2026-12-11 15:xx）
- 🔧 源选择改 `<details>` 默认折叠，标题显示选中数量；删掉未定义变量 `enabledIds` 导致的 ReferenceError（点了不高亮/全部高亮消失）；线程数"3"补标签；下载路径输入清洗外层引号。

### 根治 UCI 引号污染导致后端 crash loop（2026-12-11 14:08）
- 🐛 后端起不来：`logread` 报 `socket.gaierror: [Errno -3] Try again` @ `server_bind`，procd 6 crashes 循环重启。日志里 API 显示 `http://'127.0.0.1':8899`、下载路径显示 `''/mnt/sdb1/downloads''`（双层引号）——配置值被引号污染。
- 🔍 根因链：`read_config()` 用 `uci show` 读取，UCI 输出恒为 `key='value'`，`split('=')` 后值自带一层引号；`save_config()` 又把这个带引号的值 `uci set` 回去，引号逐层累积；init 脚本 `uci get` 拿到带引号的 host 传给 Python，`getaddrinfo("'127.0.0.1'")` 解析失败抛 EAI_AGAIN → 崩溃循环。
- 🔧 新增 `_clean_uci_value()` 循环剥离首尾成对引号，四道防线：①`read_config` 读取时清洗 ②`save_config` 写回前清洗 ③`run_server` bind 前清洗 host ④`__main__` 入口清洗 argv（host/port）。彻底切断污染链，且不误伤路径里的正常引号字符。
- 📌 设备端已有坏配置不会被新代码自动改好（UCI 里存的字面值带引号），需一次性重置配置（见交付说明里的恢复命令）。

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

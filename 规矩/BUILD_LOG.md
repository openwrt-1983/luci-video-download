# 编译与排错日志（3.2.1-2 · 2026-12-11）

> 记录本次「UCI 引号污染根治」修复的编译全过程：踩坑、结论、最终可复现命令、校验、留坑。
> 文件位置：源码目录 `规矩/BUILD_LOG.md`（与 BUILD.md / CHANGELOG.md 同目录）。

---

## 一、任务背景
- 源码目录：`/mnt/sdb1/op/video-download`（**不是** workspace 下的 `op/video-download`，那个不存在）。
- 未完成任务 = 把已写好的「UCI 引号污染根治」修复（3.2.1-2）编译成可安装的 IPK。代码侧已完成：
  - `Makefile`：`PKG_RELEASE:=1` → `:=2`（版本变 3.2.1-2）
  - `files/video_downloader.py`：新增 `_clean_uci_value()`（剥离 UCI `show`/`get` 值外层成对引号），四处调用：①`read_config` 读取 ②`save_config` 写回前 ③`run_server` bind 前 host ④`__main__` 入口 argv（host/port）
  - 新增 `build-sdk.sh`（SDK 一键编译脚本）
  - `规矩/CHANGELOG.md` 已登记这条修复（14:08 段）
- 目录里 3.2.1-1 旧 IPK 已被删，尚无 3.2.1-2 产物 → 用户要求「编译出来」。

### 修的 bug 本身
- 现象：后端 crash loop（`logread` 报 `socket.gaierror: [Errno -3] Try again` @ `server_bind`，procd 6 crashes），横幅里 API 显示 `http://'127.0.0.1':8899`、路径显示 `''/mnt/sdb1/downloads''`（双层引号）。
- 根因链：`read_config()` 用 `uci show`，输出恒为 `key='value'`，`split('=')` 后值自带一层引号；`save_config()` 又把带引号的值 `uci set` 回去 → 引号逐层累积；init 脚本 `uci get` 拿到带引号 host 传给 Python，`getaddrinfo("'127.0.0.1'")` 失败 → 崩溃循环。
- 修复：`_clean_uci_value()` 循环剥离首尾成对同种引号，四道防线切断污染链。

---

## 二、SDK 编译踩坑（三条路都失败，别重复走）

脚本自带 `build-sdk.sh`，走 OpenWrt SDK `make package/luci-video-download/compile`。连续失败：

### 坑 1：沙箱拦 touch
- 报错：`touch: setting times of '.../tmp/info/.overrides-packageinfo-106': Operation not permitted` → `prepare-tmpinfo` Error 2。
- 诊断：
  ```sh
  SDK=/mnt/sdb1/op/openwrt-sdk-22.03.3-x86-64_gcc-11.2.0_musl.Linux-x86_64
  touch "$SDK/tmp/info/.overrides-packageinfo-106"       # Operation not permitted
  echo test > "$SDK/tmp/info/.overrides-packageinfo-106"  # WRITE_OK（写入正常）
  mkdir -p "$SDK/tmp/zztest"                              # MKDIR_OK
  ```
- 结论：沙箱拦的是 `utimensat`（改时间戳）系统调用，写入/建目录正常。

### 坑 2：豁免后 scan.mk 缓存损坏
- 申请沙箱豁免后 touch 问题解决，但报：
  `make[3]: *** No rule to make target '.../tmp/info/.files-packageinfo-97'. Stop.`（发生在 `include/scan.mk:102` 的 `prepare-tmpinfo`）。

### 坑 3：清缓存重试仍失败
- 清掉 SDK 扫描 stamp 后重跑，报同样的 `No rule to make target .../files-packageinfo-147`：
  ```sh
  rm -f "$SDK"/tmp/info/.files-*.stamp* "$SDK"/tmp/info/.files-packageinfo-* \
        "$SDK"/tmp/info/.files-targetinfo-* "$SDK"/tmp/info/.overrides-* \
        "$SDK"/tmp/info/.packageinfo-*
  bash /mnt/sdb1/op/video-download/build-sdk.sh   # 仍失败
  ```
- **结论：SDK 的 `tmp/info` 扫描缓存已损坏，本地短期内修不通，别再死磕 SDK 路线。**

---

## 三、最终方案：官方等价打包（本地 gzip 外层 + tar 容器）

项目是纯脚本包、架构 `all`，无编译产物。OpenWrt 官方 `ipkg-build` 本质 = `debian-binary + control.tar.gz + data.tar.gz` 打成 tar、再用 gzip 压缩外层（**不是 ar**）。用 ar 打的包 iStoreOS 的 busybox-opkg 不认（历史坑）。本地按官方格式打，产物与 SDK 等价、opkg 可装。

源码目录现成的 `build-ipk-on-router.sh` 第 148-165 行就是同格式，照它的格式本地复刻：版本改 3.2.1-2、源从本地拷贝而非 wget。

### 可复现的完整编译命令
```sh
set -e
SRC=/mnt/sdb1/op/video-download
WORK=/tmp/lvd-ipk-build
OUT=/tmp/luci-video-download_3.2.1-2_all.ipk
rm -rf "$WORK"
mkdir -p "$WORK/pkg/DEBIAN" "$WORK/pkg/usr/bin" "$WORK/pkg/etc/init.d" "$WORK/pkg/etc/config" \
  "$WORK/pkg/usr/lib/lua/luci/controller" "$WORK/pkg/usr/lib/lua/luci/view/videodownload"
# 1) 拷贝源码（5 个文件）
cp "$SRC/files/video_downloader.py"           "$WORK/pkg/usr/bin/video_downloader.py"
cp "$SRC/root/etc/init.d/videodownload"       "$WORK/pkg/etc/init.d/videodownload"
cp "$SRC/root/etc/config/videodownload"       "$WORK/pkg/etc/config/videodownload"
cp "$SRC/luasrc/controller/videodownload.lua" "$WORK/pkg/usr/lib/lua/luci/controller/videodownload.lua"
cp "$SRC/luasrc/view/videodownload/htm.htm"   "$WORK/pkg/usr/lib/lua/luci/view/videodownload/htm.htm"
chmod 755 "$WORK/pkg/usr/bin/video_downloader.py" "$WORK/pkg/etc/init.d/videodownload"
chmod 644 "$WORK/pkg/etc/config/videodownload" \
          "$WORK/pkg/usr/lib/lua/luci/controller/videodownload.lua" \
          "$WORK/pkg/usr/lib/lua/luci/view/videodownload/htm.htm"
# 2) control（Version 3.2.1-2 / Arch all / 依赖齐全）
cat > "$WORK/pkg/DEBIAN/control" << EOF
Package: luci-video-download
Version: 3.2.1-2
Section: luci
Priority: optional
Architecture: all
Maintainer: openwrt-1983
Installed-Size: $(( $(du -sb "$WORK/pkg" --exclude="$WORK/pkg/DEBIAN" | cut -f1) / 1024 ))
Depends: python3-light, python3-uuid, python3-urllib, ffmpeg, luci-base
Source: https://github.com/openwrt-1983/luci-video-download
Conffiles:
 /etc/config/videodownload
Description: OpenWrt Video Downloader
 Multi-source video downloader with LUCI web interface.
 FFmpeg auto m3u8 decrypt and merge to MP4. TVBox subscription import.
 Download to NAS/USB, playback on TV via LAN share.
EOF
# 3) postinst（清缓存+启动+自检补启）/ prerm（IPKG_INSTROOT 守卫）
#    内容直接抄 build-ipk-on-router.sh 第 83-135 行，勿重新发明
printf '/etc/config/videodownload\n' > "$WORK/pkg/DEBIAN/conffiles"
chmod 755 "$WORK/pkg/DEBIAN/postinst" "$WORK/pkg/DEBIAN/prerm"
# 4) 打包：内层 tar.gz（owner=0 mtime=0）→ 外层 tar + gzip
cd "$WORK"
tar --owner=0 --group=0 --mtime=@0 -czf data.tar.gz -C "$WORK/pkg" usr etc
tar --owner=0 --group=0 --mtime=@0 -czf control.tar.gz -C "$WORK/pkg/DEBIAN" control conffiles postinst prerm
printf '2.0\n' > debian-binary
tar --format=gnu --sort=name -cf - --mtime=@0 \
  ./debian-binary ./data.tar.gz ./control.tar.gz | gzip -n - > "$OUT"
cp "$OUT" "$SRC/"   # 最终产物只放源码目录（规矩/BUILD.md 约定）
```

### 关键点（下次别踩）
- 外层必须是 **gzip + tar**（`file` 显示 `gzip compressed data`），不是 `ar rcs`。
- tar 加 `--owner=0 --group=0 --mtime=@0` → root:root / 可复现。
- `postinst`/`prerm` 用现成脚本里的版本（含 `${IPKG_INSTROOT}` 守卫、清 `/tmp/luci-*` 缓存、自检补启、写 `/tmp/videodownload-install.log`），别手写简化版。
- 沙箱拦 touch 改时间戳；本地打包法不依赖 touch，不受影响。

---

## 四、产出与校验
- 产物：`/mnt/sdb1/op/video-download/luci-video-download_3.2.1-2_all.ipk`（40KB）
- SHA256：`6ad84a03251b9df80ffa17476b243bcd2f29b8412f63abc5bbca13507d8f330d`
- 校验脚本（gzip 外层 → 读三个成员 → 解两层 tar）：
  ```sh
  python3 - <<'PY'
  import gzip, tarfile, io, hashlib
  p='/mnt/sdb1/op/video-download/luci-video-download_3.2.1-2_all.ipk'
  print(hashlib.sha256(open(p,'rb').read()).hexdigest())
  with gzip.open(p,'rb') as f:
      outer=tarfile.open(fileobj=f,mode='r:')
      data=outer.extractfile('./data.tar.gz').read()
      ctrl=outer.extractfile('./control.tar.gz').read()
  dt=tarfile.open(fileobj=io.BytesIO(gzip.decompress(data)),mode='r:')
  py=dt.extractfile('usr/bin/video_downloader.py').read().decode()
  print('修复函数次数:', py.count('_clean_uci_value'))   # 6
  ct=tarfile.open(fileobj=io.BytesIO(gzip.decompress(ctrl)),mode='r:')
  print(ct.extractfile('control').read().decode())
  PY
  ```
- 结果全过：
  - control Version=3.2.1-2 / Arch=all / Depends 齐全 / Conffiles 含 `/etc/config/videodownload`
  - `_clean_uci_value` 6 处、bind 前 host 与入口 argv 清洗都在
  - postinst 含清缓存 + 自检补启；debian-binary = `2.0\n`
  - data 含 5 文件：controller.lua / htm.htm / video_downloader.py / config / init.d；owner=0 / mtime=0

---

## 五、留坑 / 后续
- **设备端旧 UCI 坏配置不会被新代码自动改好**（UCI 里存的字面值已带引号）。装新包后须重置一次：
  ```sh
  uci -q delete videodownload.main
  uci commit videodownload
  /etc/init.d/videodownload restart
  ```
  否则 bind 前清洗只能兜 host，其它配置字段仍是带引号旧值。
- 本次未提交 git、未推 GitHub、未创建 v3.2.1 Release（GitHub 上最新仍是 v3.2.0）。若用户要发布再做。
- 源码改动本次未再修改（只对已有未提交改动做了编译）；本文件为本次新增记录。

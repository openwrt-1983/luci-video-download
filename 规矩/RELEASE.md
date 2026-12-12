# 发布流程

## 仓库信息

```
GitHub: https://github.com/openwrt-1983/luci-video-download
Token: 已配置在 ~/.git-credentials (ghp_*)
```

---

## 版本号规则

```
MAJOR.MINOR.PATCH-revision
  │     │     │    │
  │     │     │    └── OpenWrt package revision (ipk 里的 -1, -2)
  │     │     └─────── Bug fix / 小改动
  │     └───────────── 新功能
  └──────────────────── 破坏性改动 / 大版本
```

---

## 打包 IPK

```bash
cd /path/to/luci-video-download

# 手动打包 (不用 OpenWrt SDK)
PKG_DIR=/tmp/lvd-ipk
rm -rf "$PKG_DIR"
mkdir -p "$PKG_DIR/pkg/DEBIAN" \
         "$PKG_DIR/pkg/usr/bin" \
         "$PKG_DIR/pkg/etc/init.d" \
         "$PKG_DIR/pkg/etc/config" \
         "$PKG_DIR/pkg/usr/lib/lua/luci/controller" \
         "$PKG_DIR/pkg/usr/lib/lua/luci/view/videodownload"

# 拷贝文件
cp files/video_downloader.py        "$PKG_DIR/pkg/usr/bin/"
chmod 755 "$PKG_DIR/pkg/usr/bin/video_downloader.py"
cp root/etc/init.d/videodownload    "$PKG_DIR/pkg/etc/init.d/"
chmod 755 "$PKG_DIR/pkg/etc/init.d/videodownload"
cp root/etc/config/videodownload    "$PKG_DIR/pkg/etc/config/"
cp luasrc/controller/videodownload.lua "$PKG_DIR/pkg/usr/lib/lua/luci/controller/"
cp luasrc/view/videodownload/htm.htm   "$PKG_DIR/pkg/usr/lib/lua/luci/view/videodownload/"

# 写 DEBIAN/control
cat > "$PKG_DIR/pkg/DEBIAN/control" << 'EOF'
Package: luci-video-download
Version: 3.2.0-1
Section: utils
Architecture: all
Depends: python3-light, python3-uuid, python3-urllib, ffmpeg, luci-base
...
EOF

# 用 ar 打包
cd "$PKG_DIR/pkg"
tar czf data.tar.gz -C "$PKG_DIR/pkg" usr etc
tar czf control.tar.gz -C "$PKG_DIR/pkg/DEBIAN" control postinst prerm
echo "2.0" > debian-binary
ar rcs luci-video-download_3.2.0-1_all.ipk debian-binary control.tar.gz data.tar.gz
```

**不需要 OpenWrt SDK！** 因为全是脚本，架构 `all`。

---

## 推送到 GitHub

```bash
cd /mnt/sdb1/op/video-download

git add .
git commit -m "feat: vX.Y.Z - 改动描述"
git push origin main
```

---

## 创建 Release + 上传 IPK

```bash
export TOKEN="ghp_xxx"
export REPO="openwrt-1983/luci-video-download"
export TAG="v3.2.0"

# 1. 创建 Release
curl -X POST "https://api.github.com/repos/${REPO}/releases" \
  -H "Authorization: token ${TOKEN}" \
  -d "{\"tag_name\":\"${TAG}\",\"name\":\"luci-video-download ${TAG}\",\"body\":\"...\"}"

# 2. 上传 ipk
curl -X POST "https://uploads.github.com/repos/${REPO}/releases/<RELEASE_ID>/assets?name=luci-video-download_3.2.0-1_all.ipk" \
  -H "Authorization: token ${TOKEN}" \
  -H "Content-Type: application/octet-stream" \
  --data-binary @luci-video-download_3.2.0-1_all.ipk
```

---

## 更新现有 Release

```bash
# 删旧 asset
curl -X DELETE "https://api.github.com/repos/${REPO}/releases/assets/<ASSET_ID>" \
  -H "Authorization: token ${TOKEN}"

# 上传新 ipk (同名会报错, 先删再传)
curl -X POST "https://uploads.github.com/repos/${REPO}/releases/<RELEASE_ID>/assets?name=..." \
  ...
```

---

## 路由器安装

```bash
opkg update
opkg install python3-light python3-uuid python3-urllib ffmpeg luci-base
wget https://github.com/openwrt-1983/luci-video-download/releases/download/v3.2.0/luci-video-download_3.2.0-1_all.ipk -O /tmp/lvd.ipk
opkg install /tmp/lvd.ipk
```

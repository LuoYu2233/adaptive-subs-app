#!/usr/bin/env sh
# Adaptive Subs — macOS 一键安装脚本（免 Gatekeeper 拦截）
#
# 用法：
#   curl -fsSL https://minigwen.online/install-mac.sh | sh
#
# 原理：通过终端 curl 下载的文件不带浏览器隔离标记（com.apple.quarantine），
# 安装后直接双击即可运行，无需去「系统设置 → 隐私与安全性」手动放行。

set -eu

REPO="LuoYu2233/adaptive-subs-app"
SITE="https://minigwen.online"
COS_BASE="https://asubs-dl-1538290811.cos.ap-shanghai.myqcloud.com"
DEFAULT_VERSION="0.6.0"

info() { printf '\033[1;34m==>\033[0m %s\n' "$1"; }
ok()   { printf '\033[1;32m✔\033[0m %s\n' "$1"; }
err()  { printf '\033[1;31m✖ %s\033[0m\n' "$1" >&2; exit 1; }

if [ "$(uname -s)" != "Darwin" ]; then
  err "这个脚本仅适用于 macOS。Windows 用户请访问 ${SITE}/#download 下载安装包。"
fi

ARCH="${ASUBS_ARCH:-$(uname -m)}"
case "$ARCH" in
  arm64|aarch64) ARCH="arm64" ;;
  x86_64)
    err "检测到 Intel 芯片 Mac（x86_64）。当前预编译包仅提供 Apple Silicon（M1/M2/M3/M4）版本，Intel Mac 请参考 GitHub README 从源码运行。"
    ;;
  *) err "不支持的架构：$ARCH" ;;
esac

# 查询最新版本号与下载地址（latest.json 优先，失败则回退到默认版本）
VERSION="${ASUBS_VERSION:-}"
TAR_URL="${ASUBS_TAR_URL:-}"

if [ -z "$TAR_URL" ]; then
  LATEST_JSON="$(curl -fsSL --max-time 8 "${SITE}/latest.json" 2>/dev/null || true)"
  if [ -n "$LATEST_JSON" ]; then
    if [ -z "$VERSION" ]; then
      VERSION="$(printf '%s' "$LATEST_JSON" | sed -n 's/.*"version"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' | head -n 1)"
    fi
    TAR_URL="$(printf '%s' "$LATEST_JSON" | sed -n "s/.*\"mac_${ARCH}_tar_url\"[[:space:]]*:[[:space:]]*\"\([^\"]*\)\".*/\1/p" | head -n 1)"
  fi
fi

VERSION="${VERSION:-$DEFAULT_VERSION}"
ASSET="AdaptiveSubs-macOS-${ARCH}.tar.gz"
PRIMARY_URL="${TAR_URL:-${COS_BASE}/v${VERSION}/${ASSET}}"
FALLBACK_URL="https://github.com/${REPO}/releases/download/v${VERSION}/${ASSET}"

TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/asubs-install.XXXXXX")"
cleanup() { rm -rf "$TMP_DIR"; }
trap cleanup EXIT INT TERM

ARCHIVE="${TMP_DIR}/${ASSET}"

info "正在下载 Adaptive Subs v${VERSION}（macOS ${ARCH}）…"
if ! curl -fL --progress-bar -e "${SITE}/" -o "$ARCHIVE" "$PRIMARY_URL"; then
  if [ "$PRIMARY_URL" != "$FALLBACK_URL" ]; then
    info "主下载源不可用，切换到 GitHub Releases…"
    curl -fL --progress-bar -o "$ARCHIVE" "$FALLBACK_URL" || err "下载失败，请检查网络或前往 ${SITE}/#download 手动下载。"
  else
    err "下载失败，请检查网络或前往 ${SITE}/#download 手动下载。"
  fi
fi

info "正在解压…"
tar -xzf "$ARCHIVE" -C "$TMP_DIR"
if [ ! -d "${TMP_DIR}/AdaptiveSubs.app" ]; then
  err "压缩包里没有找到 AdaptiveSubs.app"
fi

# 优先安装到 /Applications，无写权限时自动安装到 ~/Applications（免密码）
if [ -w "/Applications" ]; then
  INSTALL_DIR="/Applications"
else
  INSTALL_DIR="${HOME}/Applications"
  mkdir -p "$INSTALL_DIR"
fi
TARGET_APP="${INSTALL_DIR}/AdaptiveSubs.app"

# 如果旧版正在运行，先温和退出
if pgrep -f "AdaptiveSubs.app/Contents/MacOS/AdaptiveSubs" >/dev/null 2>&1; then
  info "正在关闭运行中的旧版 Adaptive Subs…"
  pkill -f "AdaptiveSubs.app/Contents/MacOS/AdaptiveSubs" >/dev/null 2>&1 || true
  sleep 1
fi

info "正在安装到 ${TARGET_APP}…"
rm -rf "$TARGET_APP"
mv "${TMP_DIR}/AdaptiveSubs.app" "$TARGET_APP"
xattr -dr com.apple.quarantine "$TARGET_APP" >/dev/null 2>&1 || true

ok "安装完成：${TARGET_APP}"

# 官网「已有 N 位用户」计数：只发送一次「mac-cli」类型，不含任何个人信息；设置 ASUBS_NO_STATS=1 可跳过
if [ -z "${ASUBS_NO_STATS:-}" ]; then
  curl -fsS -m 3 -X POST "https://api.minigwen.online/stats/download?kind=mac-cli" >/dev/null 2>&1 || true
fi
echo ""
echo "  浏览器插件位置：${TARGET_APP}/Contents/Resources/浏览器插件"
echo "  （也可以在程序打开后点「浏览器插件 → 安装方法 → 打开插件文件夹」直达）"
echo ""

if [ -z "${ASUBS_NO_OPEN:-}" ]; then
  info "正在启动 Adaptive Subs…"
  open "$TARGET_APP"
fi

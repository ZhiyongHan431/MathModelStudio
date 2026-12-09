#!/bin/bash
# ==============================================================================
# MathModel Studio - macOS 一键打包并安装到「应用程序」脚本
# 使用方式：在 Mac 上双击本文件即可自动完成环境检测、构建 .app/.dmg 并安装启动
# ==============================================================================
set -e

export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:$PATH"
ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT_DIR"

echo "========================================================"
echo "  🚀 MathModel Studio macOS 一键安装程序"
echo "========================================================"
echo ""

# 1. 检测芯片架构
RAW_ARCH="$(uname -m)"
if [ "$RAW_ARCH" = "arm64" ]; then
  ARCH="arm64"
  echo "✅ 检测到 Apple Silicon 芯片 (M 系列 / arm64)"
else
  ARCH="x64"
  echo "✅ 检测到 Intel 芯片 (x64)"
fi

# 2. 检查 Homebrew / Python 3.10+ / Node.js
HAS_BREW=0
if command -v brew >/dev/null 2>&1; then
  HAS_BREW=1
fi

check_python() {
  for py in /opt/homebrew/bin/python3 /usr/local/bin/python3 python3; do
    if command -v "$py" >/dev/null 2>&1; then
      if "$py" -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" 2>/dev/null; then
        echo "$py"
        return 0
      fi
    fi
  done
  return 1
}

PY_BIN="$(check_python || true)"
if [ -z "$PY_BIN" ]; then
  if [ "$HAS_BREW" -eq 1 ]; then
    echo "📦 未检测到 Python 3.10+，正在通过 Homebrew 自动安装 python@3.12..."
    brew install python@3.12
    PY_BIN="$(check_python || true)"
  else
    echo "❌ 未检测到 Python 3.10+，请先安装 Python 3.12（https://www.python.org/downloads/macos/）后重试。"
    read -n 1 -s -r -p "按任意键退出..."
    exit 1
  fi
fi
echo "✅ Python 就绪: $($PY_BIN --version)"

if ! command -v node >/dev/null 2>&1; then
  if [ "$HAS_BREW" -eq 1 ]; then
    echo "📦 未检测到 Node.js，正在通过 Homebrew 自动安装 node..."
    brew install node
  else
    echo "❌ 未检测到 Node.js，请先安装 Node.js 20 LTS（https://nodejs.org/）后重试。"
    read -n 1 -s -r -p "按任意键退出..."
    exit 1
  fi
fi
echo "✅ Node.js 就绪: $(node -v)"

# 可选安装 Typst（让论文自动编译为高质量 PDF）
if ! command -v typst >/dev/null 2>&1 && [ "$HAS_BREW" -eq 1 ]; then
  echo "📄 正在通过 Homebrew 安装轻量 PDF 排版引擎 typst（约 40MB，失败不影响安装）..."
  brew install typst || true
fi

# 3. 如果压缩包内未附带预构建前端，则现场构建前端
if [ ! -f "$ROOT_DIR/frontend/dist/index.html" ]; then
  echo ""
  echo "🔨 正在构建前端界面..."
  cd "$ROOT_DIR/frontend"
  npm install
  npm run build
else
  echo "✅ 已内置编译好的前端资源，跳过前端编译。"
fi

# 4. 使用 Electron 打包本机原生的 .app 与 .dmg
echo ""
echo "📦 正在为当前 Mac ($ARCH) 打包原生桌面应用（首次需下载 Electron 运行时，请稍候）..."
cd "$ROOT_DIR/desktop"
npm install
npx electron-builder --mac "--$ARCH" --config electron-builder.yml

# 5. 安装到 /Applications 并启动
APP_SRC=""
for candidate in \
  "$ROOT_DIR/desktop/release/mac-arm64/MathModel Studio.app" \
  "$ROOT_DIR/desktop/release/mac/MathModel Studio.app" \
  "$ROOT_DIR/desktop/release/mac-x64/MathModel Studio.app"; do
  if [ -d "$candidate" ]; then
    APP_SRC="$candidate"
    break
  fi
done

if [ -z "$APP_SRC" ]; then
  echo "⚠️ 未找到生成的 .app，请手动打开 $ROOT_DIR/desktop/release/ 中的 .dmg 安装。"
  open "$ROOT_DIR/desktop/release"
  read -n 1 -s -r -p "按任意键退出..."
  exit 0
fi

echo ""
echo "📂 正在安装到 /Applications/MathModel Studio.app ..."
rm -rf "/Applications/MathModel Studio.app"
cp -R "$APP_SRC" "/Applications/MathModel Studio.app"
xattr -cr "/Applications/MathModel Studio.app" 2>/dev/null || true

echo ""
echo "========================================================"
echo "  🎉 安装成功！已添加到「应用程序 / Launchpad」"
echo "  同时已在 desktop/release/ 生成备份 .dmg 安装包"
echo "========================================================"
echo "正在为你启动 MathModel Studio..."
open "/Applications/MathModel Studio.app"
echo ""
read -n 1 -s -r -p "你可以关闭此窗口了（按任意键退出）..."

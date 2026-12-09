#!/bin/bash
# ==============================================================================
# MathModel Studio - 免打包极速本地启动脚本（无需安装 Node.js / Electron）
# 使用方式：双击本文件，自动配置隔离 Python 环境并在浏览器中打开工作台
# ==============================================================================
set -e

export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:$PATH"
ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
APP_DATA_DIR="$HOME/Library/Application Support/MathModelStudio/runtime"
VENV_DIR="$APP_DATA_DIR/venv"
PORT=8765

mkdir -p "$APP_DATA_DIR"

echo "========================================================"
echo "  ⚡ MathModel Studio 极速启动模式"
echo "========================================================"

PY_BIN=""
for py in /opt/homebrew/bin/python3 /usr/local/bin/python3 python3; do
  if command -v "$py" >/dev/null 2>&1; then
    if "$py" -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" 2>/dev/null; then
      PY_BIN="$py"
      break
    fi
  fi
done

if [ -z "$PY_BIN" ]; then
  echo "❌ 未检测到 Python 3.10+，请先运行 brew install python@3.12 或前往 python.org 安装。"
  read -n 1 -s -r -p "按任意键退出..."
  exit 1
fi

if [ ! -f "$VENV_DIR/.installed_v2" ]; then
  echo "📦 首次运行：正在初始化独立 Python 科学计算环境（约 1~2 分钟，仅需一次）..."
  "$PY_BIN" -m venv "$VENV_DIR"
  if command -v uv >/dev/null 2>&1; then
    uv pip install --python "$VENV_DIR/bin/python" -r "$ROOT_DIR/backend/requirements.txt"
  else
    "$VENV_DIR/bin/pip" install --upgrade pip
    "$VENV_DIR/bin/pip" install -r "$ROOT_DIR/backend/requirements.txt"
  fi
  date > "$VENV_DIR/.installed_v2"
fi

export MATHMODEL_DESKTOP=1
export MATHMODEL_DATA_DIR="$APP_DATA_DIR"
export MATHMODEL_FRONTEND_DIST="$ROOT_DIR/frontend/dist"
export PYTHONUTF8=1

echo "🌐 正在启动服务：http://127.0.0.1:$PORT"
echo "💡 关闭此终端窗口即可停止服务"
(sleep 2 && open "http://127.0.0.1:$PORT") &

cd "$ROOT_DIR/backend"
exec "$VENV_DIR/bin/python" -m uvicorn app.main:app --host 127.0.0.1 --port "$PORT"

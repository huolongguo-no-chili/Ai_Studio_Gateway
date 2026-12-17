#!/usr/bin/env bash
set -euo pipefail

# Keep credentials out of package installers, build scripts and diagnostic tools.
declare +x migration_url="${DATABASE_DIRECT_URL:-}"
unset API_KEY DATABASE_URL DATABASE_DIRECT_URL

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMFY_DIR="${COMFY_DIR:-/content/ComfyUI}"
ASR_VENV="${ASR_VENV:-/content/asr_venv}"

echo "[1/5] 记录 GPU 环境..."
nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader

echo "[2/5] 安装 uv 与主服务 Python 3.13 依赖..."
pip install -q -U uv

echo "[3/5] 安装固定版本 ComfyUI 与受管权重节点..."
COMFY_REV=237920dcce5b5c100e91789f9058c486ceeb60cc
if [ ! -d "${COMFY_DIR}/.git" ]; then
  git clone --no-checkout --filter=blob:none https://github.com/Comfy-Org/ComfyUI.git "${COMFY_DIR}"
fi
git -C "${COMFY_DIR}" fetch --depth 1 origin "${COMFY_REV}"
git -C "${COMFY_DIR}" checkout --detach "${COMFY_REV}"
uv pip install --system -q -r "${COMFY_DIR}/requirements.txt" -r "${APP_DIR}/requirements.txt"
# The extension receives the verified SSD snapshot path at process startup.

echo "[4/6] 构建 Qwen3-ASR / Aligner 独立 Python 3.12 虚拟环境..."
if [ ! -d "${ASR_VENV}" ]; then
  uv venv "${ASR_VENV}" --python 3.12 -q
fi
uv pip install --python "${ASR_VENV}/bin/python" -q qwen-asr==0.0.6 soundfile

echo "[5/6] 构建 Vue 3 + TypeScript 前端静态包 (frontend/dist)..."
if command -v npm >/dev/null 2>&1; then
  python3 "${APP_DIR}/scripts/ensure_frontend.py"
fi

if [ -n "${migration_url}" ]; then
  (cd "${APP_DIR}" && DATABASE_DIRECT_URL="${migration_url}" alembic upgrade head)
fi

echo "[6/6] 安装 Cloudflare Tunnel 客户端..."
CF_VERSION=2026.12.0
CF_SHA256=55a73f40dfac9bee4a3bde83d8e8ff9364ba35816c4921adca949dc4fb9ba3ef
if ! echo "$CF_SHA256  /content/cloudflared" | sha256sum --check --status; then
  wget -q "https://github.com/cloudflare/cloudflared/releases/download/$CF_VERSION/cloudflared-linux-amd64" -O /content/cloudflared.part
  echo "$CF_SHA256  /content/cloudflared.part" | sha256sum --check
  chmod 755 /content/cloudflared.part
  mv /content/cloudflared.part /content/cloudflared
fi
python -V
uv pip freeze --system | grep -Ei '^(torch|diffusers|transformers|audio-separator|accelerate)==' || true
"$ASR_VENV/bin/python" -c 'from importlib.metadata import version; print("qwen-asr",version("qwen-asr"))'
/content/cloudflared --version
echo "环境初始化完成。"

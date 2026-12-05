#!/usr/bin/env bash
set -e

BASE_DIR="${AI_STUDIO_DRIVE_DIR:-/content/drive/MyDrive/AI_Studio}"

echo "🔍 [1/5] 检查 GPU 与云盘模型目录..."
nvidia-smi --query-gpu=name,memory.total --format=csv,noheader
for sub in "flux3_klein" "hy_mt3/Hy-MT3-7B" "minimax_h3" "qwen3_asr" "qwen3_aligner" "separation"; do
  if [ ! -d "${BASE_DIR}/models/${sub}" ]; then
    echo "❌ 缺少云盘模型目录: ${BASE_DIR}/models/${sub}"
    exit 1
  fi
done
mkdir -p "${BASE_DIR}/outputs"

echo "⚡ [2/5] 安装 uv 与主服务 Python 依赖..."
pip install -q -U uv
uv pip install --system -q fastapi uvicorn python-multipart requests websocket-client accelerate safetensors sentencepiece protobuf "transformers>=5.25.0" "diffusers>=0.42.0" "audio-separator[gpu]"

echo "🎬 [3/5] 配置无头 ComfyUI 引擎与 MiniMax-H3 软链接..."
if [ ! -d "/content/ComfyUI" ]; then
  git clone -q --depth 1 https://github.com/comfyanonymous/ComfyUI.git /content/ComfyUI
fi
uv pip install --system -q -r /content/ComfyUI/requirements.txt

for folder in diffusion_models text_encoders vae loras; do
  mkdir -p "/content/ComfyUI/models/${folder}"
  if [ -d "${BASE_DIR}/models/minimax_h3/${folder}" ]; then
    for f in "${BASE_DIR}/models/minimax_h3/${folder}"/*; do
      [ -f "$f" ] || continue
      ln -sf "$f" "/content/ComfyUI/models/${folder}/$(basename "$f")"
    done
  fi
done

echo "🎙️ [4/5] 构建 Qwen3-ASR 独立 Python 3.12 微环境..."
if [ ! -d "/content/asr_venv" ]; then
  uv venv /content/asr_venv --python 3.12 -q
  uv pip install --python /content/asr_venv/bin/python -q qwen-asr soundfile
fi

echo "🌐 [5/5] 安装 Cloudflare 加密公网隧道客户端..."
if [ ! -f "/content/cloudflared" ]; then
  wget -q https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64 -O /content/cloudflared
  chmod +x /content/cloudflared
fi

echo "✅ 环境部署全部就绪！"

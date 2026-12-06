#!/usr/bin/env bash
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BASE_DIR="${AI_STUDIO_DRIVE_DIR:-/content/drive/MyDrive/AI_Studio}"
COMFY_DIR="${COMFY_DIR:-/content/ComfyUI}"
ASR_VENV="${ASR_VENV:-/content/asr_venv}"

echo "[1/5] 校验 GPU 与云盘 6 套模型目录..."
nvidia-smi --query-gpu=name,memory.total --format=csv,noheader

REQUIRED_DIRS=(
  "minimax_h3"
  "flux3_klein"
  "hy_mt3/Hy-MT3-7B"
  "qwen3_asr"
  "qwen3_aligner"
  "separation"
)
for sub in "${REQUIRED_DIRS[@]}"; do
  if [ ! -d "${BASE_DIR}/models/${sub}" ]; then
    echo "缺少模型目录: ${BASE_DIR}/models/${sub}"
    exit 1
  fi
done

REQUIRED_FILES=(
  "minimax_h3/diffusion_models/minimax_h3_fl2va_pruned_int8_convrot.safetensors"
  "minimax_h3/text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors"
  "minimax_h3/vae/minimax_h3_video_vae_fp16.safetensors"
  "minimax_h3/vae/minimax_h3_audio_vae_fp32.safetensors"
  "minimax_h3/loras/minimax_h3_fl2v_turbo_4step_v1.0_768p_comfyui_bf16.safetensors"
  "flux3_klein/model.safetensors"
  "flux3_klein/ae.safetensors"
  "separation/model_bs_roformer_ep_317_sdr_12.9755.ckpt"
  "separation/model_bs_roformer_ep_317_sdr_12.9755.yaml"
)
for rel in "${REQUIRED_FILES[@]}"; do
  if [ ! -f "${BASE_DIR}/models/${rel}" ]; then
    echo "缺少关键权重文件: ${BASE_DIR}/models/${rel}"
    exit 1
  fi
done
mkdir -p "${BASE_DIR}/outputs"

echo "[2/5] 安装 uv 与主服务 Python 3.13 依赖..."
pip install -q -U uv
uv pip install --system -q -r "${APP_DIR}/requirements.txt"

echo "[3/5] 配置无头 ComfyUI 与 MiniMax-H3 软链接..."
if [ ! -d "${COMFY_DIR}" ]; then
  git clone -q --depth 1 https://github.com/comfyanonymous/ComfyUI.git "${COMFY_DIR}"
fi
uv pip install --system -q -r "${COMFY_DIR}/requirements.txt"

for folder in diffusion_models text_encoders vae loras; do
  mkdir -p "${COMFY_DIR}/models/${folder}"
  if [ -d "${BASE_DIR}/models/minimax_h3/${folder}" ]; then
    for f in "${BASE_DIR}/models/minimax_h3/${folder}"/*; do
      [ -f "$f" ] || continue
      ln -sf "$f" "${COMFY_DIR}/models/${folder}/$(basename "$f")"
    done
  fi
done

echo "[4/5] 构建 Qwen3-ASR / Aligner 独立 Python 3.12 虚拟环境..."
if [ ! -d "${ASR_VENV}" ]; then
  uv venv "${ASR_VENV}" --python 3.12 -q
fi
uv pip install --python "${ASR_VENV}/bin/python" -q qwen-asr soundfile

echo "[5/5] 安装 Cloudflare Tunnel 客户端..."
if [ ! -s "/content/cloudflared" ] || [ ! -x "/content/cloudflared" ]; then
  rm -f /content/cloudflared
  wget -q https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64 -O /content/cloudflared
  chmod +x /content/cloudflared
fi

echo "环境初始化完成。"
echo "启动服务: uvicorn app.main:app --host 127.0.0.1 --port 8000"

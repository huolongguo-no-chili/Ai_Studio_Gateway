"""全局配置与云端模型落盘路径契约。"""

from __future__ import annotations

import os
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Tuple

from app.core.local_access import validate_api_key


@dataclass(frozen=True)
class ModelSpec:
    """单个模型的静态元数据与磁盘校验契约。"""

    id: str
    name: str
    repo: str
    category: str
    endpoint: str
    default_async: bool
    directory: Path
    required_files: List[str] = field(default_factory=list)
    vram_hint_gb: float = 0.0
    ram_hint_gb: float = 0.0
    isolated_venv: bool = False


def _load_fallback_db_env() -> Dict[str, str]:
    """按需从项目 .env 或本机私有 ~/.ai-studio-gateway/database.env 读取默认数据库配置（单元测试环境下默认隔离跳过）。"""
    if os.environ.get("AI_STUDIO_TESTING") == "1" or "unittest" in sys.modules or "pytest" in sys.modules:
        return {}
    values: Dict[str, str] = {}
    candidates = [
        Path.home() / ".ai-studio-gateway" / "database.env",
        Path(__file__).resolve().parent.parent / ".env",
    ]
    for path in candidates:
        try:
            if not path.is_file():
                continue
            for raw in path.read_text(encoding="utf-8").splitlines():
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                values[k.strip()] = v.strip().strip("'\"")
        except OSError:
            continue
    return values


def normalize_db_url(raw_url: str) -> str:
    """将标准 postgres:// 或 postgresql:// 连接串统一规范化为 SQLAlchemy psycopg v3 驱动前缀。"""
    url = (raw_url or "").strip()
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url[len("postgres://") :]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url[len("postgresql://") :]
    return url


class Settings:
    """集中读取环境变量与固定落盘契约。"""

    def __init__(self) -> None:
        self.app_root: Path = Path(__file__).resolve().parent.parent
        self.static_dir: Path = Path(__file__).resolve().parent / "static"
        self.frontend_dist_dir: Path = Path(
            os.environ.get("FRONTEND_DIST_DIR", str(self.app_root / "frontend" / "dist"))
        )
        fallback_env = _load_fallback_db_env()
        self.database_url: str = normalize_db_url(
            os.environ.get("DATABASE_URL", fallback_env.get("DATABASE_URL", ""))
        )
        self.database_direct_url: str = normalize_db_url(
            os.environ.get(
                "DATABASE_DIRECT_URL",
                fallback_env.get("DATABASE_DIRECT_URL", self.database_url),
            )
        )
        self.drive_dir: Path = Path(os.environ.get("AI_STUDIO_DRIVE_DIR", "/content/drive/MyDrive/AI_Studio"))
        self.models_dir: Path = self.drive_dir / "models"
        self.output_dir: Path = Path(os.environ.get("AI_STUDIO_OUTPUT_DIR", str(self.drive_dir / "outputs")))
        self.tmp_dir: Path = Path(os.environ.get("AI_STUDIO_TMP_DIR", "/tmp/ai_studio_gateway_tmp"))
        self.comfy_dir: Path = Path(os.environ.get("COMFY_DIR", "/content/ComfyUI"))
        self.comfy_url: str = os.environ.get("COMFY_URL", "http://127.0.0.1:8188").rstrip("/")
        self.comfy_log_path: Path = Path(os.environ.get("COMFY_LOG_PATH", "/content/comfyui.log"))
        self.asr_python: str = os.environ.get("ASR_PYTHON", "/content/asr_venv/bin/python")
        self.asr_daemon_script: Path = Path(__file__).resolve().parent / "workers" / "asr_daemon.py"
        raw_key = os.getenv("API_KEY")
        self.api_key: str = validate_api_key(raw_key) if raw_key else ""
        self.max_upload_mb: int = int(os.environ.get("MAX_UPLOAD_MB", "512"))
        self.request_download_timeout: int = int(os.environ.get("DOWNLOAD_TIMEOUT_SEC", "120"))
        self.minimax_timeout_sec: int = int(os.environ.get("MINIMAX_TIMEOUT_SEC", "1800"))

        # 精确模型目录契约（严禁更改真实落盘路径）
        self.minimax_h3_dir: Path = self.models_dir / "minimax_h3"
        self.flux3_klein_dir: Path = self.models_dir / "flux3_klein"
        self.hy_mt3_dir: Path = self.models_dir / "hy_mt3" / "Hy-MT3-7B"
        self.qwen3_asr_dir: Path = self.models_dir / "qwen3_asr"
        self.qwen3_aligner_dir: Path = self.models_dir / "qwen3_aligner"
        self.separation_dir: Path = self.models_dir / "separation"

        # MiniMax-H3 精确文件名契约
        self.minimax_unet_file: str = "minimax_h3_fl2va_pruned_int8_convrot.safetensors"
        self.minimax_clip_file: str = "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors"
        self.minimax_video_vae_file: str = "minimax_h3_video_vae_fp16.safetensors"
        self.minimax_audio_vae_file: str = "minimax_h3_audio_vae_fp32.safetensors"
        self.minimax_turbo_lora_file: str = "minimax_h3_fl2v_turbo_4step_v1.0_768p_comfyui_bf16.safetensors"

        # BS-RoFormer 精确文件名契约
        self.bs_roformer_ckpt: str = "model_bs_roformer_ep_317_sdr_12.9755.ckpt"
        self.bs_roformer_yaml: str = "model_bs_roformer_ep_317_sdr_12.9755.yaml"

        self.model_specs: Dict[str, ModelSpec] = {
            "minimax_h3": ModelSpec(
                id="minimax_h3",
                name="MiniMax-H3",
                repo="Comfy-Org/MiniMax-H3",
                category="video",
                endpoint="/api/v1/minimax-h3/generations",
                default_async=True,
                directory=self.minimax_h3_dir,
                required_files=[
                    f"diffusion_models/{self.minimax_unet_file}",
                    f"text_encoders/{self.minimax_clip_file}",
                    f"vae/{self.minimax_video_vae_file}",
                    f"vae/{self.minimax_audio_vae_file}",
                    f"loras/{self.minimax_turbo_lora_file}",
                ],
                vram_hint_gb=20.0,
                ram_hint_gb=22.0,
            ),
            "flux3_klein": ModelSpec(
                id="flux3_klein",
                name="FLUX.3 Image Klein",
                repo="black-forest-labs/flux-3-image-klein",
                category="image",
                endpoint="/api/v1/flux3-klein/generations",
                default_async=True,
                directory=self.flux3_klein_dir,
                required_files=[
                    "model.safetensors",
                    "ae.safetensors",
                    "config.json",
                    "transformer/config.json",
                    "vae/config.json",
                ],
                vram_hint_gb=18.0,
                ram_hint_gb=20.0,
            ),
            "hy_mt3": ModelSpec(
                id="hy_mt3",
                name="Tencent Hy-MT3-7B",
                repo="tencent/Hy-MT3-7B",
                category="translation",
                endpoint="/api/v1/hy-mt3/translations",
                default_async=False,
                directory=self.hy_mt3_dir,
                required_files=["config.json"],
                vram_hint_gb=14.5,
                ram_hint_gb=15.0,
            ),
            "qwen3_asr": ModelSpec(
                id="qwen3_asr",
                name="Qwen3-ASR-1.7B",
                repo="Qwen/Qwen3-ASR-1.7B",
                category="asr",
                endpoint="/api/v1/qwen3-asr/transcriptions",
                default_async=False,
                directory=self.qwen3_asr_dir,
                required_files=["config.json"],
                vram_hint_gb=4.5,
                ram_hint_gb=5.0,
                isolated_venv=True,
            ),
            "qwen3_aligner": ModelSpec(
                id="qwen3_aligner",
                name="Qwen3-ForcedAligner-0.6B",
                repo="Qwen/Qwen3-ForcedAligner-0.6B",
                category="alignment",
                endpoint="/api/v1/qwen3-aligner/alignments",
                default_async=False,
                directory=self.qwen3_aligner_dir,
                required_files=["config.json"],
                vram_hint_gb=1.8,
                ram_hint_gb=2.2,
                isolated_venv=True,
            ),
            "bs_roformer": ModelSpec(
                id="bs_roformer",
                name="BS-RoFormer Viperx-1297",
                repo="BS-RoFormer Viperx-1297",
                category="separation",
                endpoint="/api/v1/bs-roformer/separations",
                default_async=True,
                directory=self.separation_dir,
                required_files=[self.bs_roformer_ckpt, self.bs_roformer_yaml],
                vram_hint_gb=1.5,
                ram_hint_gb=2.0,
            ),
        }

        self._disk_cache_lock = threading.Lock()
        self._disk_cache: Dict[str, Tuple[float, Dict[str, object]]] = {}
        self._disk_cache_ttl: float = 60.0

    def ensure_runtime_dirs(self) -> None:
        """Only SSD staging is required to start the gateway."""
        self.tmp_dir.mkdir(parents=True, exist_ok=True)

    def invalidate_disk_cache(self) -> None:
        """清空模型磁盘检查缓存，强制下次重新扫描云盘路径。"""
        with self._disk_cache_lock:
            self._disk_cache.clear()

    def check_model_disk_status(self, model_id: str, force: bool = False) -> Dict[str, object]:
        """校验指定模型在磁盘上的就绪状态与缺失文件（带 60s 缓存，避免阻塞 Google Drive FUSE）。"""
        now = time.monotonic()
        if not force:
            with self._disk_cache_lock:
                cached = self._disk_cache.get(model_id)
                if cached is not None and (now - cached[0]) < self._disk_cache_ttl:
                    return dict(cached[1])

        spec = self.model_specs[model_id]
        missing: List[str] = []
        if not spec.directory.exists():
            missing = list(spec.required_files) or [str(spec.directory)]
        else:
            for rel in spec.required_files:
                if not (spec.directory / rel).exists():
                    missing.append(rel)
        result: Dict[str, object] = {
            "disk_ready": len(missing) == 0,
            "model_dir": str(spec.directory),
            "missing_files": missing,
        }
        with self._disk_cache_lock:
            self._disk_cache[model_id] = (now, result)
        return dict(result)


settings = Settings()

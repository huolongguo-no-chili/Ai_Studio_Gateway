"""MiniMax-H3 视频生成 Schema 定义（支持比例与清晰度独立字段及自定义像素）。"""

from __future__ import annotations

from typing import Dict, Literal, Optional, Tuple

from pydantic import BaseModel, Field

MINIMAX_ASPECT_RATIOS = Literal["16:9", "9:16", "1:1", "4:3", "3:4", "21:9"]
MINIMAX_RESOLUTIONS = Literal["480p", "768p"]

# 严格 32 倍数对齐的标准分辨率映射表 (aspect_ratio, resolution) -> (width, height)
MINIMAX_RESOLUTION_MAP: Dict[Tuple[str, str], Tuple[int, int]] = {
    ("16:9", "480p"): (864, 480),
    ("9:16", "480p"): (480, 864),
    ("1:1", "480p"): (640, 640),
    ("4:3", "480p"): (736, 544),
    ("3:4", "480p"): (544, 736),
    ("21:9", "480p"): (1024, 448),
    ("16:9", "768p"): (1344, 768),
    ("9:16", "768p"): (768, 1344),
    ("1:1", "768p"): (960, 960),
    ("4:3", "768p"): (1024, 768),
    ("3:4", "768p"): (768, 1024),
    ("21:9", "768p"): (1536, 672),
}

MINIMAX_SAMPLERS = Literal[
    "res_multistep",
    "euler",
    "euler_ancestral",
    "dpmpp_2m",
    "dpmpp_2m_sde",
    "dpmpp_sde",
    "dpmpp_3m_sde",
    "heun",
    "heunpp2",
    "uni_pc",
    "uni_pc_bh2",
    "lcm",
    "ddim",
]

MINIMAX_SCHEDULERS = Literal[
    "simple",
    "beta",
    "normal",
    "karras",
    "exponential",
    "sgm_uniform",
    "ddim_uniform",
    "linear_quadratic",
    "kl_optimal",
]


class MiniMaxH3Request(BaseModel):
    """Comfy-Org/MiniMax-H3 (fl2va) 独立视频生成请求参数。"""

    prompt: str = Field(..., min_length=1, max_length=4000, description="画面动作与声音提示词")
    aspect_ratio: MINIMAX_ASPECT_RATIOS = Field(
        default="16:9", description="画面比例（当 width/height 未显式传入时生效）"
    )
    resolution: MINIMAX_RESOLUTIONS = Field(
        default="480p", description="清晰度档位：480p（极速）或 768p（原生高清）"
    )
    width: Optional[int] = Field(
        default=None, ge=256, le=1920, description="自定义视频宽度（可选，自动对齐 32 倍数）"
    )
    height: Optional[int] = Field(
        default=None, ge=256, le=1920, description="自定义视频高度（可选，自动对齐 32 倍数）"
    )
    duration_sec: Optional[float] = Field(
        default=5.0, ge=0.5, le=30.0, description="目标时长（秒），当 frame_length 未指定时生效"
    )
    frame_length: Optional[int] = Field(
        default=None, ge=5, le=720, description="精确帧数，自动向上对齐 17k + 5 网格"
    )
    fps: float = Field(default=24.0, ge=8.0, le=60.0, description="输出视频帧率")
    first_frame: Optional[str] = Field(
        default=None, description="首帧图片（URL 或 Base64；multipart 可用 first_frame_file）"
    )
    last_frame: Optional[str] = Field(
        default=None, description="尾帧图片（URL 或 Base64；multipart 可用 last_frame_file）"
    )
    use_turbo_lora: bool = Field(default=True, description="启用 4 步 Turbo LoRA 加速")
    lora_strength: float = Field(default=1.0, ge=0.0, le=1.5, description="Turbo LoRA 强度")
    steps: Optional[int] = Field(
        default=None, ge=1, le=100, description="采样步数（留空时 Turbo=4 / 标准=20）"
    )
    sampler_name: MINIMAX_SAMPLERS = Field(
        default="res_multistep", description="ComfyUI 采样器名称"
    )
    scheduler: MINIMAX_SCHEDULERS = Field(
        default="simple", description="ComfyUI 噪声调度器"
    )
    denoise: float = Field(default=1.0, ge=0.05, le=1.0, description="去噪强度")
    seed: Optional[int] = Field(
        default=None, ge=0, le=2**48 - 1, description="随机种子，留空自动随机"
    )
    enable_audio: bool = Field(default=True, description="是否解码并封装原生双声道音频")
    output_format: Literal["mp4", "webm"] = Field(default="mp4", description="输出视频封装格式")
    sync: bool = Field(default=False, description="是否同步等待结果返回（默认 false 走 202 异步队列）")

    def resolved_width(self) -> int:
        if self.width is not None:
            return max(256, min(1920, (self.width // 32) * 32))
        return MINIMAX_RESOLUTION_MAP[(self.aspect_ratio, self.resolution)][0]

    def resolved_height(self) -> int:
        if self.height is not None:
            return max(256, min(1920, (self.height // 32) * 32))
        return MINIMAX_RESOLUTION_MAP[(self.aspect_ratio, self.resolution)][1]

    def resolved_frame_length(self) -> int:
        raw_frames = (
            self.frame_length
            if self.frame_length is not None
            else max(5, round((self.duration_sec or 5.0) * self.fps))
        )
        # 合法上限 <= 720 的最大 17k + 5 网格值为 719 (17 * 42 + 5)
        clamped = max(5, min(719, int(raw_frames)))
        remainder = (clamped - 5) % 17
        aligned = clamped if remainder == 0 else clamped + (17 - remainder)
        return min(719, aligned)

    def resolved_steps(self) -> int:
        if self.steps is not None:
            return self.steps
        return 4 if self.use_turbo_lora else 20


class MiniMaxH3Result(BaseModel):
    model: str = "minimax_h3"
    filename: str
    url: str
    width: int
    height: int
    frame_length: int
    fps: float
    duration_sec: float
    steps: int
    sampler_name: str
    scheduler: str
    seed: int
    use_turbo_lora: bool
    enable_audio: bool
    output_format: str
    elapsed_sec: float

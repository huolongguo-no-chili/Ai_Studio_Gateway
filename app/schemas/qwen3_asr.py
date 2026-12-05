"""Qwen3-ASR-1.7B 语音识别 Schema 定义（完整 30 语言 + 22 中文方言枚举）。"""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

# 官方 Qwen3-ASR 30 种核心语言
QWEN3_ASR_CORE_LANGUAGES = (
    "Chinese",
    "English",
    "Cantonese",
    "Arabic",
    "German",
    "French",
    "Spanish",
    "Portuguese",
    "Indonesian",
    "Italian",
    "Korean",
    "Russian",
    "Thai",
    "Vietnamese",
    "Japanese",
    "Turkish",
    "Hindi",
    "Malay",
    "Dutch",
    "Swedish",
    "Danish",
    "Finnish",
    "Polish",
    "Czech",
    "Filipino",
    "Persian",
    "Greek",
    "Hungarian",
    "Macedonian",
    "Romanian",
)

# 官方 Qwen3-ASR 22 种中文方言与地区口音
QWEN3_ASR_CHINESE_DIALECTS = (
    "Anhui",
    "Dongbei",
    "Fujian",
    "Gansu",
    "Guizhou",
    "Hebei",
    "Henan",
    "Hubei",
    "Hunan",
    "Jiangxi",
    "Ningxia",
    "Shandong",
    "Shaanxi",
    "Shanxi",
    "Sichuan",
    "Tianjin",
    "Yunnan",
    "Zhejiang",
    "Cantonese (Hong Kong)",
    "Cantonese (Guangdong)",
    "Wu",
    "Minnan",
)

Qwen3ASRLanguage = Literal[
    "auto",
    # 30 Core Languages
    "Chinese",
    "English",
    "Cantonese",
    "Arabic",
    "German",
    "French",
    "Spanish",
    "Portuguese",
    "Indonesian",
    "Italian",
    "Korean",
    "Russian",
    "Thai",
    "Vietnamese",
    "Japanese",
    "Turkish",
    "Hindi",
    "Malay",
    "Dutch",
    "Swedish",
    "Danish",
    "Finnish",
    "Polish",
    "Czech",
    "Filipino",
    "Persian",
    "Greek",
    "Hungarian",
    "Macedonian",
    "Romanian",
    # 22 Chinese Dialects
    "Anhui",
    "Dongbei",
    "Fujian",
    "Gansu",
    "Guizhou",
    "Hebei",
    "Henan",
    "Hubei",
    "Hunan",
    "Jiangxi",
    "Ningxia",
    "Shandong",
    "Shaanxi",
    "Shanxi",
    "Sichuan",
    "Tianjin",
    "Yunnan",
    "Zhejiang",
    "Cantonese (Hong Kong)",
    "Cantonese (Guangdong)",
    "Wu",
    "Minnan",
]


class Qwen3ASRRequest(BaseModel):
    """Qwen/Qwen3-ASR-1.7B 独立语音识别请求参数。"""

    audio: Optional[str] = Field(
        default=None, description="音频输入（公网 URL 或 Base64；multipart 可传 file）"
    )
    audio_url: Optional[str] = Field(default=None, description="音频公网 URL（audio 别名）")
    audio_base64: Optional[str] = Field(default=None, description="音频 Base64（audio 别名）")
    language: Qwen3ASRLanguage = Field(
        default="auto", description="指定语种或方言（30 语言 + 22 方言，默认 auto 自动检测）"
    )
    context: Optional[str] = Field(
        default=None,
        max_length=2000,
        description="可选领域热词、专有名词或前文语境提示（Qwen3ASRModel.transcribe 原生 context 参数）",
    )
    with_timestamps: bool = Field(
        default=False, description="是否串联 Qwen3-ForcedAligner-0.6B 输出毫秒级时间戳"
    )
    max_new_tokens: int = Field(
        default=1024, ge=64, le=8192, description="单段最大解码 Token 数"
    )
    max_inference_batch_size: int = Field(
        default=32, ge=1, le=128, description="推理最大微批大小"
    )
    response_format: Literal["json", "text", "srt", "vtt"] = Field(
        default="json", description="返回格式"
    )
    sync: bool = Field(default=True, description="是否同步返回结果")

    def resolve_audio_ref(self) -> Optional[str]:
        return self.audio or self.audio_url or self.audio_base64


class TimestampToken(BaseModel):
    text: str
    start_time: float
    end_time: float


class SubtitleSegment(BaseModel):
    start_time: float
    end_time: float
    text: str


class Qwen3ASRResult(BaseModel):
    model: str = "qwen3_asr"
    language: Optional[str] = None
    requested_language: str
    text: str
    with_timestamps: bool
    timestamps: List[TimestampToken] = Field(default_factory=list)
    segments: List[SubtitleSegment] = Field(default_factory=list)
    srt: Optional[str] = None
    vtt: Optional[str] = None
    elapsed_sec: float
    meta: Dict[str, Any] = Field(default_factory=dict)

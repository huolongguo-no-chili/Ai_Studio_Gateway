"""Qwen3-ForcedAligner-0.6B 强制时间轴对齐 Schema 定义（严格校验 11 种官方支持语种）。"""

from __future__ import annotations

from typing import List, Literal, Optional

from pydantic import BaseModel, Field

from app.schemas.qwen3_asr import SubtitleSegment, TimestampToken

# 官方 Qwen3-ForcedAligner-0.6B 支持的 11 种语言
QWEN3_ALIGNER_LANGUAGES = (
    "Chinese",
    "English",
    "Cantonese",
    "Japanese",
    "Korean",
    "French",
    "German",
    "Italian",
    "Portuguese",
    "Russian",
    "Spanish",
)

Qwen3AlignerLanguage = Literal[
    "Chinese",
    "English",
    "Cantonese",
    "Japanese",
    "Korean",
    "French",
    "German",
    "Italian",
    "Portuguese",
    "Russian",
    "Spanish",
]


class Qwen3AlignerRequest(BaseModel):
    """Qwen/Qwen3-ForcedAligner-0.6B 独立音文强制对齐请求参数。"""

    audio: Optional[str] = Field(
        default=None, description="音频输入（公网 URL 或 Base64；multipart 可传 file）"
    )
    audio_url: Optional[str] = Field(default=None, description="音频公网 URL（audio 别名）")
    audio_base64: Optional[str] = Field(default=None, description="音频 Base64（audio 别名）")
    text: str = Field(..., min_length=1, max_length=20000, description="已知台词或歌词原文")
    language: Qwen3AlignerLanguage = Field(
        default="Chinese", description="对齐语言（严格支持官方 11 种语言）"
    )
    granularity: Literal["word", "char"] = Field(
        default="word", description="时间轴输出粒度：word（词/原生单元）或 char（字级细分）"
    )
    response_format: Literal["json", "srt", "vtt"] = Field(
        default="json", description="返回格式"
    )
    sync: bool = Field(default=True, description="是否同步返回结果")

    def resolve_audio_ref(self) -> Optional[str]:
        return self.audio or self.audio_url or self.audio_base64


class Qwen3AlignerResult(BaseModel):
    model: str = "qwen3_aligner"
    language: str
    granularity: str
    text: str
    alignments: List[TimestampToken]
    segments: List[SubtitleSegment]
    srt: str
    vtt: str
    elapsed_sec: float

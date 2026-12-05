"""Tencent Hy-MT3-7B 多语种翻译 Schema 定义。"""

from __future__ import annotations

from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field, model_validator

HY_MT3_FORMAT_TYPES = Literal["plain", "srt", "json", "html", "markdown"]


class HyMT3Request(BaseModel):
    """tencent/Hy-MT3-7B 独立多语种翻译请求参数。"""

    text: Optional[str] = Field(default=None, description="单条待翻译文本")
    texts: Optional[List[str]] = Field(
        default=None, max_length=200, description="批量待翻译文本数组（字幕批量翻译场景）"
    )
    source_lang: Optional[str] = Field(
        default=None, max_length=64, description="源语种全称（可选，留空自动检测）"
    )
    target_lang: str = Field(
        default="Chinese", min_length=1, max_length=64, description="目标语种全称"
    )
    format_type: HY_MT3_FORMAT_TYPES = Field(
        default="plain",
        description="结构锁定模式：plain（纯文本）/ srt（字幕保时间码）/ json（保键名）/ html / markdown",
    )
    glossary: Optional[Dict[str, str]] = Field(
        default=None, description="术语表字典 {原术语: 目标译法}"
    )
    context: Optional[str] = Field(
        default=None, max_length=4000, description="背景上下文参考信息"
    )
    temperature: float = Field(
        default=0.2, ge=0.0, le=2.0, description="采样温度（0 表示贪婪解码）"
    )
    top_p: float = Field(default=0.6, ge=0.01, le=1.0, description="核采样概率阈值")
    top_k: int = Field(default=20, ge=0, le=100, description="Top-K 采样数（0 为不限）")
    repetition_penalty: float = Field(
        default=1.05, ge=1.0, le=2.0, description="重复惩罚系数"
    )
    max_new_tokens: int = Field(
        default=1024, ge=16, le=8192, description="单条译文最大生成 Token 数"
    )
    sync: bool = Field(default=True, description="是否同步返回结果（大批量可设为 false 走异步）")

    @model_validator(mode="after")
    def validate_inputs(self) -> "HyMT3Request":
        has_single = self.text is not None and len(self.text.strip()) > 0
        has_batch = self.texts is not None and len(self.texts) > 0
        if not has_single and not has_batch:
            raise ValueError("必须提供非空的 text 或 texts 字段")
        if has_batch and any(not isinstance(t, str) for t in self.texts or []):
            raise ValueError("texts 数组中每项必须为字符串")
        return self


class HyMT3Result(BaseModel):
    model: str = "hy_mt3"
    source_lang: Optional[str] = None
    target_lang: str
    translated_text: Optional[str] = None
    translations: List[str]
    count: int
    elapsed_sec: float

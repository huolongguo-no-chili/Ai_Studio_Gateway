"""BS-RoFormer Viperx-1297 人声与伴奏分离 Schema 定义。"""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, model_validator


class MDXCParams(BaseModel):
    """python-audio-separator MDXC / RoFormer 底层推理参数。"""

    segment_size: int = Field(default=256, ge=32, le=1024, description="推理切片尺寸")
    override_model_segment_size: bool = Field(
        default=False, description="是否强制覆盖模型 YAML 中的默认 segment_size"
    )
    overlap: int = Field(
        default=8, ge=2, le=50, description="切片重叠次数（越大质量越高、耗时越长）"
    )
    batch_size: int = Field(default=1, ge=1, le=16, description="单次推理批大小")
    pitch_shift: int = Field(
        default=0, ge=-12, le=12, description="分离前临时移调半音数（-12~+12）"
    )


class BSRoFormerRequest(BaseModel):
    """BS-RoFormer Viperx-1297 独立音轨分离请求参数。"""

    audio: Optional[str] = Field(
        default=None, description="音视频输入（公网 URL 或 Base64；multipart 可传 file）"
    )
    audio_url: Optional[str] = Field(default=None, description="音视频公网 URL（audio 别名）")
    audio_base64: Optional[str] = Field(default=None, description="音视频 Base64（audio 别名）")
    output_format: Literal["wav", "flac", "mp3", "m4a"] = Field(
        default="wav", description="输出音频格式"
    )
    bitrate: Optional[str] = Field(
        default="320k", pattern=r"^\d+[kKmM]?$", description="有损编码比特率（如 320k / 192k）"
    )
    sample_rate: int = Field(
        default=44100, ge=8000, le=192000, description="输出采样率（Hz）"
    )
    output_single_stem: Optional[Literal["Vocals", "Instrumental"]] = Field(
        default=None, description="仅导出单轨（null=双轨全出 / Vocals / Instrumental）"
    )
    normalization_threshold: float = Field(
        default=0.9, ge=0.1, le=1.0, description="峰值归一化阈值"
    )
    amplification_threshold: float = Field(
        default=0.0, ge=0.0, le=1.0, description="低音量增益放大阈值（0 关闭）"
    )
    invert_using_spec: bool = Field(
        default=False, description="是否采用频谱反相方式计算副轨"
    )
    use_autocast: bool = Field(
        default=True, description="GPU 环境下启用 PyTorch 自动混合精度推理加速（CPU 自动关闭）"
    )
    use_soundfile: bool = Field(
        default=False, description="使用 soundfile 写入输出音频，长音频时可避免内存溢出"
    )
    mdxc_params: MDXCParams = Field(
        default_factory=MDXCParams, description="MDXC / RoFormer 高级推理参数"
    )
    sync: bool = Field(default=False, description="是否同步返回结果（长音频推荐 false 走异步）")

    @model_validator(mode="before")
    @classmethod
    def merge_flat_mdxc_fields(cls, data: Any) -> Any:
        """兼容 multipart 表单以平铺字段传入 mdxc_params 键。"""
        if not isinstance(data, dict):
            return data
        merged = dict(data)
        mdxc_keys = (
            "segment_size",
            "override_model_segment_size",
            "overlap",
            "batch_size",
            "pitch_shift",
        )
        raw_mdxc = merged.get("mdxc_params")
        mdxc_dict: Dict[str, Any] = dict(raw_mdxc) if isinstance(raw_mdxc, dict) else {}
        for k in mdxc_keys:
            if k in merged and merged[k] is not None:
                mdxc_dict[k] = merged.pop(k)
        if mdxc_dict:
            merged["mdxc_params"] = mdxc_dict
        return merged

    def resolve_audio_ref(self) -> Optional[str]:
        return self.audio or self.audio_url or self.audio_base64


class StemFileItem(BaseModel):
    stem: str
    filename: str
    url: str
    format: str


class BSRoFormerResult(BaseModel):
    model: str = "bs_roformer"
    output_format: str
    sample_rate: int
    stems: List[StemFileItem]
    elapsed_sec: float

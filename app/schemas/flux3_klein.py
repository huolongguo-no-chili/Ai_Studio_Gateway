"""FLUX.3 Image Klein 生图与多图编辑 Schema 定义。"""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator


class LayoutBox(BaseModel):
    """FLUX.3 官方 0~1000 归一化 Bounding Box 布局项（[y_min, x_min, y_max, x_max]）。"""

    id: str = Field(..., min_length=1, max_length=64, description="区域 ID，对应 prompt 中的 <id>")
    bbox: Optional[List[int]] = Field(
        default=None, description="目标框 [y_min, x_min, y_max, x_max]，范围 0~1000"
    )
    src_bbox: Optional[List[int]] = Field(
        default=None, description="参考图源框 [y_min, x_min, y_max, x_max]，范围 0~1000"
    )
    tgt_bbox: Optional[List[int]] = Field(
        default=None, description="参考图目标框 [y_min, x_min, y_max, x_max]，范围 0~1000"
    )
    desc: Optional[str] = Field(default=None, max_length=500, description="该区域内容描述")

    @field_validator("bbox", "src_bbox", "tgt_bbox")
    @classmethod
    def validate_coords(cls, value: Optional[List[int]]) -> Optional[List[int]]:
        if value is None:
            return None
        if len(value) != 4:
            raise ValueError("坐标必须为 4 个整数 [y_min, x_min, y_max, x_max]")
        y1, x1, y2, x2 = value
        for c in value:
            if not (0 <= c <= 1000):
                raise ValueError("坐标值必须在 0~1000 之间")
        if y1 > y2 or x1 > x2:
            raise ValueError("坐标必须满足 y_min <= y_max 且 x_min <= x_max")
        return value

    @model_validator(mode="after")
    def validate_has_box(self) -> "LayoutBox":
        if self.bbox is None and self.src_bbox is None and self.tgt_bbox is None:
            raise ValueError("layout_boxes 中每项至少需提供 bbox、src_bbox 或 tgt_bbox 之一")
        return self

    def to_prompt_dict(self) -> Dict[str, Any]:
        payload: Dict[str, Any] = {"id": self.id}
        if self.bbox is not None:
            payload["bbox"] = self.bbox
        if self.src_bbox is not None:
            payload["src_bbox"] = self.src_bbox
        if self.tgt_bbox is not None:
            payload["tgt_bbox"] = self.tgt_bbox
        if self.desc:
            payload["desc"] = self.desc
        return payload


class Flux3KleinRequest(BaseModel):
    """black-forest-labs/flux-3-image-klein 独立生图与多图编辑请求参数。"""

    prompt: str = Field(..., min_length=1, max_length=8000, description="图像描述或编辑指令")
    reference_images: List[str] = Field(
        default_factory=list,
        max_length=10,
        description="最多 10 张参考图（URL 或 Base64），顺序映射 <ref_image_0>..<ref_image_9>",
    )
    layout_boxes: Optional[List[LayoutBox]] = Field(
        default=None,
        max_length=32,
        description="可选结构化 Bounding Box 布局数组（0~1000 坐标）",
    )
    width: int = Field(default=1024, ge=256, le=2048, description="输出宽度，自动对齐 16 倍数")
    height: int = Field(default=1024, ge=256, le=2048, description="输出高度，自动对齐 16 倍数")
    num_inference_steps: int = Field(default=16, ge=1, le=50, description="推理采样步数")
    num_images: int = Field(default=1, ge=1, le=4, description="生成图像数量")
    seed: Optional[int] = Field(
        default=None, ge=0, le=2**31 - 1, description="基础随机种子，留空自动随机"
    )
    output_format: Literal["png", "webp", "jpeg"] = Field(
        default="png", description="输出图像格式"
    )
    output_quality: int = Field(
        default=95, ge=1, le=100, description="编码质量（webp/jpeg 生效，png 映射压缩率）"
    )
    sync: bool = Field(default=False, description="是否同步等待结果返回（false 则入队异步执行）")

    def resolved_width(self) -> int:
        return max(256, (self.width // 16) * 16)

    def resolved_height(self) -> int:
        return max(256, (self.height // 16) * 16)


class Flux3ImageItem(BaseModel):
    index: int
    filename: str
    url: str
    seed: int
    width: int
    height: int
    format: str


class Flux3KleinResult(BaseModel):
    model: str = "flux3_klein"
    effective_prompt: str
    num_inference_steps: int
    reference_count: int
    images: List[Flux3ImageItem]
    elapsed_sec: float

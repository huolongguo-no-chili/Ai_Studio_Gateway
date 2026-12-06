"""FLUX.3 Image Klein 生图与多图编辑 Schema 定义（支持 1K/2K 清晰度与比例分离）。"""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field, field_validator, model_validator

FLUX3_ASPECT_RATIOS = Literal["1:1", "16:9", "9:16", "4:3", "3:4", "21:9"]
FLUX3_RESOLUTIONS = Literal["1K", "2K"]

# 严格 16 倍数对齐的标准分辨率映射表 (aspect_ratio, resolution) -> (width, height)
FLUX3_RESOLUTION_MAP: Dict[Tuple[str, str], Tuple[int, int]] = {
    ("1:1", "1K"): (1024, 1024),
    ("16:9", "1K"): (1360, 768),
    ("9:16", "1K"): (768, 1360),
    ("4:3", "1K"): (1152, 864),
    ("3:4", "1K"): (864, 1152),
    ("21:9", "1K"): (1536, 656),
    ("1:1", "2K"): (2048, 2048),
    ("16:9", "2K"): (2048, 1152),
    ("9:16", "2K"): (1152, 2048),
    ("4:3", "2K"): (2048, 1536),
    ("3:4", "2K"): (1536, 2048),
    ("21:9", "2K"): (2048, 880),
}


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
    aspect_ratio: FLUX3_ASPECT_RATIOS = Field(
        default="1:1", description="画面比例（当 width/height 未显式传入时生效）"
    )
    resolution: FLUX3_RESOLUTIONS = Field(
        default="1K", description="清晰度档位：1K（标准高速）或 2K（超清）"
    )
    width: Optional[int] = Field(
        default=None, ge=256, le=4096, description="自定义宽度（可选，自动对齐 16 倍数，最高 4096）"
    )
    height: Optional[int] = Field(
        default=None, ge=256, le=4096, description="自定义高度（可选，自动对齐 16 倍数，最高 4096）"
    )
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
    num_inference_steps: int = Field(default=16, ge=1, le=50, description="推理采样步数（蒸馏推荐 16）")
    max_sequence_length: int = Field(
        default=512, ge=128, le=1024, description="Qwen3-VL 文本编码最大序列长度"
    )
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
        if self.width is not None:
            return max(256, min(4096, (self.width // 16) * 16))
        return FLUX3_RESOLUTION_MAP[(self.aspect_ratio, self.resolution)][0]

    def resolved_height(self) -> int:
        if self.height is not None:
            return max(256, min(4096, (self.height // 16) * 16))
        return FLUX3_RESOLUTION_MAP[(self.aspect_ratio, self.resolution)][1]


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

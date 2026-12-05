"""系统级通用 Schema 定义。"""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

ModelIdLiteral = Literal[
    "minimax_h3",
    "flux3_klein",
    "hy_mt3",
    "qwen3_asr",
    "qwen3_aligner",
    "bs_roformer",
]


class ErrorDetail(BaseModel):
    code: str
    message: str
    details: Optional[Any] = None


class ErrorResponse(BaseModel):
    error: ErrorDetail


class VramUnloadRequest(BaseModel):
    model: Optional[ModelIdLiteral] = Field(
        default=None, description="指定卸载的模型 ID，留空则释放全部显存"
    )


class VramPreloadRequest(BaseModel):
    model: ModelIdLiteral = Field(..., description="需要预热加载到显存的模型 ID")


class SystemHealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    version: str
    uptime_sec: float
    cuda_available: bool
    gpu_name: str
    vram_used_gb: float
    vram_free_gb: float
    vram_total_gb: float
    vram_utilization_pct: float
    resident_model: Optional[str] = None
    resident_since: Optional[float] = None
    busy: bool = False
    active_model: Optional[str] = None
    queue_length: int
    running_tasks: int
    total_tasks: int


class ModelStatusItem(BaseModel):
    id: str
    name: str
    repo: str
    category: str
    endpoint: str
    default_async: bool
    vram_hint_gb: float
    isolated_venv: bool
    disk_ready: bool
    resident: bool
    model_dir: str
    missing_files: List[str] = Field(default_factory=list)


class ModelsListResponse(BaseModel):
    resident_model: Optional[str] = None
    models: List[ModelStatusItem]


class TaskInfoResponse(BaseModel):
    task_id: str
    model: str
    status: Literal["queued", "running", "succeeded", "failed"]
    created_at: float
    started_at: Optional[float] = None
    finished_at: Optional[float] = None
    elapsed_sec: Optional[float] = None
    params_summary: Dict[str, Any] = Field(default_factory=dict)
    result: Optional[Dict[str, Any]] = None
    error: Optional[ErrorDetail] = None
    poll_url: Optional[str] = None

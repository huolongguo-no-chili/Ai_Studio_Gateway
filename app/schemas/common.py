"""系统级通用 Schema 定义（含 GPU 显存与系统内存双层控制）。"""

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
        default=None, description="指定卸载显存的模型 ID，留空则释放全部 GPU 显存"
    )
    keep_in_ram: Optional[bool] = Field(
        default=None,
        description="卸载显存后是否保留在系统内存（None 时自动遵循该模型是否已手动入驻 RAM）",
    )
    async_mode: bool = Field(
        default=False, description="是否以非阻塞后台模式执行（前端推荐 true 避免隧道超时）"
    )


class VramPreloadRequest(BaseModel):
    model: ModelIdLiteral = Field(..., description="需要预热加载到 GPU 显存的模型 ID")
    async_mode: bool = Field(
        default=False, description="是否以非阻塞后台模式执行（前端推荐 true 避免隧道超时）"
    )


class RamPreloadRequest(BaseModel):
    model: ModelIdLiteral = Field(
        ..., description="需要加载（或从显存撤回）至系统内存（CPU RAM）常驻的模型 ID"
    )
    async_mode: bool = Field(
        default=False, description="是否以非阻塞后台模式执行（前端推荐 true 避免隧道超时）"
    )


class RamUnloadRequest(BaseModel):
    model: Optional[ModelIdLiteral] = Field(
        default=None, description="指定卸载系统内存的模型 ID，留空则清空全部常驻 RAM 模型并压缩系统堆"
    )
    async_mode: bool = Field(
        default=False, description="是否以非阻塞后台模式执行（前端推荐 true 避免隧道超时）"
    )


class DiskSyncRequest(BaseModel):
    op_id: Optional[str] = None
    model: ModelIdLiteral = Field(..., description="需要从云盘拉取到本地高速磁盘的模型 ID")


class DiskClearRequest(BaseModel):
    op_id: Optional[str] = None
    model: Optional[ModelIdLiteral] = Field(
        default=None, description="指定清理本地磁盘缓存的模型 ID，留空则清理全部已缓存模型"
    )


class DiskSyncStatus(BaseModel):
    seq: int = 0
    scanned_files: int = 0
    scanned_bytes: int = 0
    phase: Optional[str] = None
    total_bytes: int = 0
    written_bytes: int = 0
    verified_files: int = 0
    committed_bytes: int = 0
    received_bytes: int = 0
    heartbeat_at: Optional[float] = None
    started_at: Optional[float] = None
    last_activity: Optional[float] = None
    elapsed_sec: Optional[float] = None
    op_id: Optional[str] = None
    status: Literal["idle", "running", "succeeded", "failed", "cancelled"] = "idle"
    progress_pct: float = 0.0
    copied_gb: float = 0.0
    total_gb: float = 0.0
    speed_mb_s: float = 0.0
    eta_sec: Optional[float] = None
    done_files: int = 0
    total_files: int = 0
    current_file: Optional[str] = None
    message: Optional[str] = None
    error: Optional[str] = None


class ResourceOpStatus(BaseModel):
    error_details: Optional[Dict[str, Any]] = None
    heartbeat_at: Optional[float] = None
    op_id: Optional[str] = None
    status: Literal["idle", "running", "succeeded", "failed"] = "idle"
    action: Optional[str] = None
    model: Optional[str] = None
    started_at: Optional[float] = None
    finished_at: Optional[float] = None
    elapsed_sec: Optional[float] = None
    progress_pct: Optional[float] = None
    message: Optional[str] = None
    error: Optional[str] = None


class SystemHealthResponse(BaseModel):
    model_states: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    boot_id: Optional[str] = None
    status: Literal["ok"] = "ok"
    version: str
    uptime_sec: float
    cuda_available: bool
    gpu_name: str
    vram_used_gb: float
    vram_free_gb: float
    vram_total_gb: float
    vram_utilization_pct: float
    gpu_utilization_pct: float = 0.0
    ram_used_gb: float
    ram_free_gb: float
    ram_total_gb: float
    ram_utilization_pct: float
    disk_used_gb: float = 0.0
    disk_free_gb: float = 0.0
    disk_total_gb: float = 0.0
    disk_utilization_pct: float = 0.0
    resident_model: Optional[str] = None
    resident_since: Optional[float] = None
    vram_models: List[str] = Field(default_factory=list)
    ram_models: List[str] = Field(default_factory=list)
    uncertain_models: List[str] = Field(default_factory=list)
    busy: bool = False
    active_model: Optional[str] = None
    busy_detail: Optional[str] = None
    busy_progress_pct: Optional[float] = None
    resource_op: Optional[ResourceOpStatus] = None
    disk_ops: Dict[str, DiskSyncStatus] = Field(default_factory=dict)
    subservices: Dict[str, str] = Field(default_factory=dict)
    queue_length: int
    running_tasks: int
    total_tasks: int


class ModelStatusItem(BaseModel):
    update_available: Optional[bool] = None
    drive_checked: bool = False
    evidence: Dict[str, Any] = Field(default_factory=dict)
    id: str
    name: str
    repo: str
    category: str
    endpoint: str
    default_async: bool
    vram_hint_gb: float
    ram_hint_gb: float
    isolated_venv: bool
    disk_ready: bool
    drive_ready: bool = False
    local_disk_ready: bool = False
    needs_disk_sync: bool = False
    local_cached_gb: float = 0.0
    total_size_gb: float = 0.0
    disk_sync: Optional[DiskSyncStatus] = None
    resident: bool
    in_vram: bool
    in_ram: bool
    device_detail: str = "unloaded"
    model_dir: str
    missing_files: List[str] = Field(default_factory=list)


class ModelsListResponse(BaseModel):
    resident_model: Optional[str] = None
    vram_models: List[str] = Field(default_factory=list)
    ram_models: List[str] = Field(default_factory=list)
    uncertain_models: List[str] = Field(default_factory=list)
    models: List[ModelStatusItem]


class TaskTimelineEvent(BaseModel):
    ts: float
    elapsed_sec: float = 0.0
    stage: str
    status: Literal["info", "ok", "warn", "err"] = "info"
    message: str


class TaskProgress(BaseModel):
    observed_at: Optional[float] = None
    stage: str
    progress_pct: Optional[float] = Field(default=None, ge=0, le=100)


class TaskInfoResponse(BaseModel):
    node_boot_id: Optional[str] = None
    has_ephemeral_media: bool = False
    media_available: Optional[bool] = None
    media_files: List[str] = Field(default_factory=list)
    heartbeat_at: Optional[float] = None
    phase: Optional[str] = None
    seq: int = 0
    engine_stopped_at: Optional[float] = None
    cancel_requested_at: Optional[float] = None
    task_id: str
    model: str
    mode: Literal["async", "sync"] = "async"
    endpoint: Optional[str] = None
    status: Literal["queued", "running", "succeeded", "failed", "cancelled"]
    progress: Optional[TaskProgress] = None
    created_at: float
    started_at: Optional[float] = None
    finished_at: Optional[float] = None
    elapsed_sec: Optional[float] = None
    params_summary: Dict[str, Any] = Field(default_factory=dict)
    request_details: Dict[str, Any] = Field(default_factory=dict)
    timeline: List[TaskTimelineEvent] = Field(default_factory=list)
    vram_snapshot: Dict[str, Any] = Field(default_factory=dict)
    result: Optional[Dict[str, Any]] = None
    error: Optional[ErrorDetail] = None
    poll_url: Optional[str] = None

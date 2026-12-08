"""SQLAlchemy 2.0 规范化 ORM 模型（与海外 PostgreSQL 云端三张核心表 100% 映射）。"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

JsonVariant = JSON().with_variant(JSONB(), "postgresql")
BigIntPk = BigInteger().with_variant(Integer(), "sqlite")


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    """统一声明式 ORM 基类。"""


class GatewayNode(Base):
    """算力实例节点表：记录每次启动的硬件信息、隧道地址与在线状态。"""

    __tablename__ = "gateway_nodes"

    boot_id: Mapped[str] = mapped_column(Text, primary_key=True)
    gpu_name: Mapped[str] = mapped_column(Text, nullable=False)
    vram_total_gb: Mapped[float] = mapped_column(Numeric(6, 2, asdecimal=False), nullable=False, default=0.0)
    ram_total_gb: Mapped[float] = mapped_column(Numeric(6, 2, asdecimal=False), nullable=False, default=0.0)
    public_origin: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    app_version: Mapped[str] = mapped_column(Text, nullable=False)
    git_commit: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="online")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    last_heartbeat_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    __table_args__ = (
        Index("gateway_nodes_status_heartbeat_idx", "status", last_heartbeat_at.desc()),
    )


class InferenceTask(Base):
    """六模型同步/异步推理任务主表（严禁存入任何图像/音视频二进制流或大体积 Base64）。"""

    __tablename__ = "inference_tasks"

    task_id: Mapped[str] = mapped_column(Text, primary_key=True)
    node_boot_id: Mapped[Optional[str]] = mapped_column(
        Text, ForeignKey("gateway_nodes.boot_id", ondelete="SET NULL"), nullable=True
    )
    model_id: Mapped[str] = mapped_column(Text, nullable=False)
    mode: Mapped[str] = mapped_column(Text, nullable=False, default="async")
    endpoint: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(Text, nullable=False, default="queued")
    phase: Mapped[str] = mapped_column(Text, nullable=False, default="queued")
    idempotency_key: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    request_fingerprint: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    params_summary: Mapped[Dict[str, Any]] = mapped_column(JsonVariant, nullable=False, default=dict)
    request_details: Mapped[Dict[str, Any]] = mapped_column(JsonVariant, nullable=False, default=dict)
    result_payload: Mapped[Optional[Dict[str, Any]]] = mapped_column(JsonVariant, nullable=True)
    has_ephemeral_media: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    media_files: Mapped[List[str]] = mapped_column(JsonVariant, nullable=False, default=list)
    vram_snapshot: Mapped[Dict[str, Any]] = mapped_column(JsonVariant, nullable=False, default=dict)
    error_code: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    error_details: Mapped[Optional[Any]] = mapped_column(JsonVariant, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    cancel_requested_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    elapsed_sec: Mapped[Optional[float]] = mapped_column(Numeric(10, 2, asdecimal=False), nullable=True)

    events: Mapped[List["TaskTimelineEvent"]] = relationship(
        "TaskTimelineEvent",
        back_populates="task",
        cascade="all, delete-orphan",
        order_by="TaskTimelineEvent.seq",
    )

    __table_args__ = (
        Index("inference_tasks_node_boot_id_idx", "node_boot_id"),
        Index("inference_tasks_created_task_idx", created_at.desc(), task_id.desc()),
        Index("inference_tasks_model_created_idx", "model_id", created_at.desc(), task_id.desc()),
        Index("inference_tasks_status_created_idx", "status", created_at.desc(), task_id.desc()),
        Index("inference_tasks_idempotency_idx", "idempotency_key"),
    )


class TaskTimelineEvent(Base):
    """任务执行时间线明细子表（一对多拆分，保证任务列表大数量级分页毫秒级响应）。"""

    __tablename__ = "task_timeline_events"

    id: Mapped[int] = mapped_column(BigIntPk, primary_key=True, autoincrement=True)
    task_id: Mapped[str] = mapped_column(
        Text, ForeignKey("inference_tasks.task_id", ondelete="CASCADE"), nullable=False
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    stage: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="info")
    message: Mapped[str] = mapped_column(Text, nullable=False)
    elapsed_sec: Mapped[float] = mapped_column(Numeric(10, 2, asdecimal=False), nullable=False, default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)

    task: Mapped["InferenceTask"] = relationship("InferenceTask", back_populates="events")

    __table_args__ = (
        UniqueConstraint("task_id", "seq", name="task_timeline_events_task_seq_key"),
    )

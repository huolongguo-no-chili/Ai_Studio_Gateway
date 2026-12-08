"""任务与时间线规范化数据仓库（确保非结构化媒体零入库、主表列表毫秒级分页）。"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
import re
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlsplit, urlunsplit

from sqlalchemy import func, or_, select, tuple_
from sqlalchemy.orm import Session, selectinload, sessionmaker

from app.db.models import GatewayNode, InferenceTask, TaskTimelineEvent

logger = logging.getLogger("gateway.db.repo")

_DATA_URI_RE = re.compile(r"^data:([^;,]+);base64,(.+)$", re.DOTALL)
_RAW_B64_RE = re.compile(r"^[A-Za-z0-9+/=_-]+$")


def dt_from_ts(ts: Optional[float]) -> Optional[datetime]:
    if ts is None:
        return None
    return datetime.fromtimestamp(float(ts), tz=timezone.utc)


def ts_from_dt(dt: Optional[datetime]) -> Optional[float]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return round(dt.timestamp(), 3)


def sanitize_structured_payload(obj: Any, *, strip_urls: bool = False, _depth: int = 0) -> Any:
    """
    递归清洗入库 JSON 载荷，严格保障非结构化二进制媒体（图片/音视频流/大段 Base64）零字节入库：
    - 剥离一切 bytes / Data-URI / 长 Base64 字符串为体积元数据摘要；
    - strip_urls=True 时将临时文件 URL 归一化为无签名相对路径（出库时按节点在线状态动态现签）。
    """
    if _depth > 8:
        return str(obj)[:200]
    if obj is None or isinstance(obj, (bool, int, float)):
        return obj
    if isinstance(obj, (bytes, bytearray, memoryview)):
        kb = round(len(obj) / 1024, 1)
        return f"<ephemeral-binary · 约 {kb} KB>"
    if isinstance(obj, str):
        m = _DATA_URI_RE.match(obj)
        if m:
            mime = m.group(1)
            approx_kb = round(len(m.group(2)) * 3 / 4 / 1024, 1)
            return f"<data-uri {mime} · base64 约 {approx_kb} KB>"
        stripped = obj.replace("\n", "").replace("\r", "")
        if len(stripped) > 512 and " " not in obj[:512] and _RAW_B64_RE.match(stripped[:512]):
            approx_kb = round(len(stripped) * 3 / 4 / 1024, 1)
            return f"<base64 载荷 · 约 {approx_kb} KB>"
        if not strip_urls and obj.startswith(("http://", "https://", "/api/")) and "?" in obj:
            parsed = urlsplit(obj)
            return urlunsplit((parsed.scheme, parsed.netloc.rsplit("@", 1)[-1], parsed.path, "[redacted]", ""))
        if len(obj) > 16000:
            return f"{obj[:12000]}...（共 {len(obj)} 字符，超出单字段上限已截断）"
        return obj
    if isinstance(obj, dict):
        cleaned = {
            str(k): sanitize_structured_payload(v, strip_urls=strip_urls, _depth=_depth + 1)
            for k, v in obj.items()
        }
        if strip_urls and isinstance(cleaned.get("filename"), str):
            fname = cleaned["filename"]
            for url_key in ("url", "video_url", "download_url"):
                if url_key in cleaned:
                    cleaned[url_key] = f"/api/v1/files/{fname}"
        return cleaned
    if isinstance(obj, (list, tuple)):
        limit = 5000 if strip_urls else 120
        items = [sanitize_structured_payload(v, strip_urls=strip_urls, _depth=_depth + 1) for v in obj[:limit]]
        if len(obj) > limit:
            items.append(f"...（其余 {len(obj) - limit} 项已省略）")
        return items
    return str(obj)[:300]


def _json_utf8_len(obj: Any) -> int:
    return len(json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8"))


def _truncate_utf8_str(val: str, max_bytes: int) -> str:
    encoded = val.encode("utf-8")
    if len(encoded) <= max_bytes:
        return val
    prefix = encoded[: max(64, max_bytes - 96)].decode("utf-8", errors="ignore")
    return f"{prefix}...（共 {len(val)} 字符，按入库字节上限已折叠）"


def enforce_json_byte_budget(obj: Any, max_bytes: int, *, is_result: bool = False) -> Dict[str, Any]:
    """
    严格确保写入 PostgreSQL JSONB 字段的 UTF-8 体积低于表级 pg_column_size CHECK 约束：
    - request_details 约束 <= 65536 字节（预算控制在 46000 字节内）；
    - result_payload  约束 <= 262144 字节（预算控制在 210000 字节内）。
    """
    data: Dict[str, Any] = dict(obj) if isinstance(obj, dict) else {"value": obj}
    if _json_utf8_len(data) <= max_bytes:
        return data

    # 第 1 级：优先裁剪大体积逐词时间轴列表（保留核心正文与断句）
    if is_result:
        for list_key in ("timestamps", "alignments", "segments", "translations"):
            arr = data.get(list_key)
            if isinstance(arr, list) and len(arr) > 40:
                total_len = len(arr)
                keep = max(20, min(150, int(len(arr) * max_bytes / max(1, _json_utf8_len(data)) * 0.6)))
                data[list_key] = arr[:keep]
                data[f"_{list_key}_truncated"] = f"原共 {total_len} 项，数据库仅归档前 {keep} 项摘要"
                if _json_utf8_len(data) <= max_bytes:
                    return data

    # 第 2 级：折叠超长字符串与大数组（如 20000 汉字台词或大批量 texts）
    per_str_budget = max(1024, max_bytes // max(2, len(data) + 1))
    compacted: Dict[str, Any] = {}
    for k, v in data.items():
        if isinstance(v, str):
            compacted[k] = _truncate_utf8_str(v, per_str_budget)
        elif isinstance(v, list):
            slice_limit = 30 if not is_result else 80
            trimmed = [
                _truncate_utf8_str(item, 512) if isinstance(item, str) else item
                for item in v[:slice_limit]
            ]
            if len(v) > slice_limit:
                trimmed.append(f"...（其余 {len(v) - slice_limit} 项已折叠）")
            compacted[k] = trimmed
        else:
            compacted[k] = v

    if _json_utf8_len(compacted) <= max_bytes:
        compacted["_storage_compacted"] = True
        return compacted

    # 第 3 级兜底：确保任何极端嵌套结构 100% 不会触发 PostgreSQL CheckViolation
    preview = _truncate_utf8_str(json.dumps(compacted, ensure_ascii=False, default=str), max_bytes - 256)
    return {"_storage_compacted": True, "summary_preview": preview}


class TaskRepository:
    """封装面向 PostgreSQL / SQLite 的规范化任务持久化访问。"""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def ensure_node_exists(self, boot_id: str, app_version: str = "5.0.0") -> None:
        """幂等确保当前 boot_id 在 gateway_nodes 表中存在，保障外键引用完整。"""
        if not boot_id:
            return
        now = datetime.now(timezone.utc)
        with self._session_factory() as session:
            node = session.get(GatewayNode, boot_id)
            if node is None:
                session.add(
                    GatewayNode(
                        boot_id=boot_id,
                        gpu_name="initializing",
                        vram_total_gb=0.0,
                        ram_total_gb=0.0,
                        public_origin=None,
                        app_version=app_version,
                        git_commit=None,
                        status="online",
                        started_at=now,
                        last_heartbeat_at=now,
                    )
                )
                session.commit()

    def register_node(
        self,
        *,
        boot_id: str,
        gpu_name: str,
        vram_total_gb: float,
        ram_total_gb: float,
        public_origin: Optional[str],
        app_version: str,
        git_commit: Optional[str],
    ) -> None:
        now = datetime.now(timezone.utc)
        with self._session_factory() as session:
            node = session.get(GatewayNode, boot_id)
            if node is None:
                node = GatewayNode(
                    boot_id=boot_id,
                    gpu_name=gpu_name or "CPU",
                    vram_total_gb=round(float(vram_total_gb or 0.0), 2),
                    ram_total_gb=round(float(ram_total_gb or 0.0), 2),
                    public_origin=public_origin or None,
                    app_version=app_version,
                    git_commit=git_commit,
                    status="online",
                    started_at=now,
                    last_heartbeat_at=now,
                )
                session.add(node)
            else:
                node.gpu_name = gpu_name or node.gpu_name
                node.vram_total_gb = round(float(vram_total_gb or 0.0), 2)
                node.ram_total_gb = round(float(ram_total_gb or 0.0), 2)
                node.public_origin = public_origin or node.public_origin
                node.app_version = app_version
                node.git_commit = git_commit or node.git_commit
                node.status = "online"
                node.last_heartbeat_at = now
            session.commit()

    def mark_node_offline(self, boot_id: str) -> None:
        now = datetime.now(timezone.utc)
        with self._session_factory() as session:
            node = session.get(GatewayNode, boot_id)
            if node is not None:
                node.status = "offline"
                node.last_heartbeat_at = now
                session.commit()

    def recover_interrupted_tasks(self, current_boot_id: Optional[str] = None) -> List[str]:
        """将先前未正常结束的 queued/running 任务收敛为 gateway_restarted 终态。"""
        now = datetime.now(timezone.utc)
        recovered_ids: List[str] = []
        with self._session_factory() as session:
            stmt = (
                select(InferenceTask)
                .options(selectinload(InferenceTask.events))
                .where(InferenceTask.status.in_(("queued", "running")))
            )
            if current_boot_id is not None:
                stmt = stmt.where(
                    or_(InferenceTask.node_boot_id.is_(None), InferenceTask.node_boot_id != current_boot_id)
                )
            rows = list(session.scalars(stmt).all())
            for task in rows:
                recovered_ids.append(task.task_id)
                task.status = "failed"
                task.phase = "failed"
                task.finished_at = now
                task.error_code = "gateway_restarted"
                task.error_message = "网关已重启，先前的任务已中断"
                next_seq = max((e.seq for e in task.events), default=0) + 1
                created_ts = ts_from_dt(task.created_at) or now.timestamp()
                session.add(
                    TaskTimelineEvent(
                        task_id=task.task_id,
                        seq=next_seq,
                        stage="执行中断",
                        status="err",
                        message="网关已重启，先前的任务已中断",
                        elapsed_sec=round(max(0.0, now.timestamp() - created_ts), 2),
                        created_at=now,
                    )
                )
            if rows:
                session.commit()
        return recovered_ids

    def find_by_idempotency_key(self, key: str) -> Optional[InferenceTask]:
        if not key:
            return None
        with self._session_factory() as session:
            stmt = (
                select(InferenceTask)
                .options(selectinload(InferenceTask.events))
                .where(InferenceTask.idempotency_key == key)
                .order_by(InferenceTask.created_at.desc())
                .limit(1)
            )
            return session.scalars(stmt).first()

    def create_task(
        self,
        *,
        task_id: str,
        node_boot_id: Optional[str],
        model_id: str,
        mode: str,
        endpoint: str,
        created_at: float,
        params_summary: Dict[str, Any],
        request_details: Dict[str, Any],
        idempotency_key: Optional[str],
        request_fingerprint: Optional[str],
        initial_stage: str = "等待调度",
        initial_message: str = "等待单卡执行权",
    ) -> None:
        created_dt = dt_from_ts(created_at) or datetime.now(timezone.utc)
        clean_summary = sanitize_structured_payload(params_summary or {})
        raw_clean_details = sanitize_structured_payload(request_details or {})
        clean_details = enforce_json_byte_budget(
            raw_clean_details if isinstance(raw_clean_details, dict) else {},
            46000,
            is_result=False,
        )
        with self._session_factory() as session:
            task = InferenceTask(
                task_id=task_id,
                node_boot_id=node_boot_id,
                model_id=model_id,
                mode=mode,
                endpoint=endpoint or "",
                status="queued",
                phase="queued",
                idempotency_key=idempotency_key,
                request_fingerprint=request_fingerprint,
                params_summary=clean_summary if isinstance(clean_summary, dict) else {},
                request_details=clean_details if isinstance(clean_details, dict) else {},
                has_ephemeral_media=False,
                media_files=[],
                vram_snapshot={},
                created_at=created_dt,
            )
            session.add(task)
            session.flush()
            session.add(
                TaskTimelineEvent(
                    task_id=task_id,
                    seq=1,
                    stage=initial_stage,
                    status="info",
                    message=initial_message,
                    elapsed_sec=0.0,
                    created_at=created_dt,
                )
            )
            session.commit()

    def mark_running(
        self,
        *,
        task_id: str,
        started_at: float,
        created_at: float,
        seq: int,
        before_snapshot: Dict[str, Any],
        stage: str = "取得执行权",
        message: str = "已复核权重驻留及依赖",
    ) -> None:
        started_dt = dt_from_ts(started_at) or datetime.now(timezone.utc)
        with self._session_factory() as session:
            task = session.get(InferenceTask, task_id)
            if task is None:
                return
            task.status = "running"
            task.phase = "running"
            task.started_at = started_dt
            snap = dict(task.vram_snapshot or {})
            snap["before"] = sanitize_structured_payload(before_snapshot or {})
            task.vram_snapshot = snap
            session.add(
                TaskTimelineEvent(
                    task_id=task_id,
                    seq=seq,
                    stage=stage,
                    status="info",
                    message=message,
                    elapsed_sec=round(max(0.0, started_at - created_at), 2),
                    created_at=started_dt,
                )
            )
            session.commit()

    def append_event(
        self,
        *,
        task_id: str,
        seq: int,
        stage: str,
        message: str,
        status: str,
        ts: float,
        elapsed_sec: float,
    ) -> None:
        with self._session_factory() as session:
            if session.get(InferenceTask, task_id) is None:
                return
            session.add(
                TaskTimelineEvent(
                    task_id=task_id,
                    seq=seq,
                    stage=stage,
                    status=status,
                    message=message,
                    elapsed_sec=round(max(0.0, elapsed_sec), 2),
                    created_at=dt_from_ts(ts) or datetime.now(timezone.utc),
                )
            )
            session.commit()

    def mark_cancel_requested(
        self,
        *,
        task_id: str,
        was_queued: bool,
        cancel_ts: float,
        created_at: float,
        started_at: Optional[float],
        seq: int,
    ) -> None:
        cancel_dt = dt_from_ts(cancel_ts) or datetime.now(timezone.utc)
        with self._session_factory() as session:
            task = session.get(InferenceTask, task_id)
            if task is None:
                return
            task.cancel_requested_at = cancel_dt
            if was_queued:
                task.status = "cancelled"
                task.phase = "cancelled"
                task.finished_at = cancel_dt
                task.elapsed_sec = (
                    round(max(0.0, cancel_ts - started_at), 2) if started_at is not None else 0.0
                )
                task.error_code = "task_cancelled"
                task.error_message = "任务在排队阶段已取消"
            else:
                task.phase = "cancelling"
            session.add(
                TaskTimelineEvent(
                    task_id=task_id,
                    seq=seq,
                    stage="停止任务",
                    status="warn",
                    message="已取消排队" if was_queued else "等待引擎确认停止",
                    elapsed_sec=round(max(0.0, cancel_ts - created_at), 2),
                    created_at=cancel_dt,
                )
            )
            session.commit()

    def mark_succeeded(
        self,
        *,
        task_id: str,
        finished_at: float,
        created_at: float,
        started_at: Optional[float],
        result: Dict[str, Any],
        media_files: List[str],
        after_snapshot: Dict[str, Any],
        seq: int,
    ) -> None:
        fin_dt = dt_from_ts(finished_at) or datetime.now(timezone.utc)
        raw_clean_result = sanitize_structured_payload(result, strip_urls=True)
        clean_result = enforce_json_byte_budget(
            raw_clean_result if isinstance(raw_clean_result, dict) else {"value": raw_clean_result},
            210000,
            is_result=True,
        )
        with self._session_factory() as session:
            task = session.get(InferenceTask, task_id)
            if task is None:
                return
            task.status = "succeeded"
            task.phase = "succeeded"
            task.finished_at = fin_dt
            task.elapsed_sec = (
                round(max(0.0, finished_at - started_at), 2) if started_at is not None else 0.0
            )
            task.result_payload = clean_result if isinstance(clean_result, dict) else {"value": clean_result}
            task.has_ephemeral_media = bool(media_files)
            task.media_files = list(media_files)
            snap = dict(task.vram_snapshot or {})
            snap["after"] = sanitize_structured_payload(after_snapshot or {})
            task.vram_snapshot = snap
            session.add(
                TaskTimelineEvent(
                    task_id=task_id,
                    seq=seq,
                    stage="完成",
                    status="ok",
                    message="推理结果已落库" if not media_files else "推理结果已落库，临时媒体已就绪可及时下载",
                    elapsed_sec=round(max(0.0, finished_at - created_at), 2),
                    created_at=fin_dt,
                )
            )
            session.commit()

    def mark_failed_or_cancelled(
        self,
        *,
        task_id: str,
        stopped: bool,
        finished_at: float,
        created_at: float,
        started_at: Optional[float],
        error_code: str,
        error_message: str,
        error_details: Any,
        seq: int,
    ) -> None:
        fin_dt = dt_from_ts(finished_at) or datetime.now(timezone.utc)
        with self._session_factory() as session:
            task = session.get(InferenceTask, task_id)
            if task is None:
                return
            if task.status == "cancelled":
                return
            final_status = "cancelled" if stopped else "failed"
            task.status = final_status
            task.phase = final_status
            task.finished_at = fin_dt
            task.elapsed_sec = (
                round(max(0.0, finished_at - started_at), 2) if started_at is not None else 0.0
            )
            task.error_code = error_code
            task.error_message = error_message
            task.error_details = (
                sanitize_structured_payload(error_details) if error_details is not None else None
            )
            session.add(
                TaskTimelineEvent(
                    task_id=task_id,
                    seq=seq,
                    stage="执行结束",
                    status="warn" if stopped else "err",
                    message=error_message,
                    elapsed_sec=round(max(0.0, finished_at - created_at), 2),
                    created_at=fin_dt,
                )
            )
            session.commit()

    def get_task(self, task_id: str, *, include_events: bool = True) -> Optional[InferenceTask]:
        with self._session_factory() as session:
            stmt = select(InferenceTask).where(InferenceTask.task_id == task_id)
            if include_events:
                stmt = stmt.options(selectinload(InferenceTask.events))
            return session.scalars(stmt).first()

    def list_tasks(
        self,
        *,
        model: Optional[str] = None,
        status: Optional[str] = None,
        mode: Optional[str] = None,
        active: bool = False,
        page: Optional[int] = None,
        page_size: Optional[int] = None,
        cursor: Optional[Tuple[float, str]] = None,
        limit: Optional[int] = None,
    ) -> Tuple[List[InferenceTask], int]:
        """支持标准页码分页（page + page_size 返回 total）与游标查询，列表默认不拉取 events 子表。"""
        with self._session_factory() as session:
            filters = []
            if active:
                filters.append(InferenceTask.status.in_(("queued", "running")))
            if model:
                filters.append(InferenceTask.model_id == model)
            if status:
                filters.append(InferenceTask.status == status)
            if mode:
                filters.append(InferenceTask.mode == mode)

            count_stmt = select(func.count()).select_from(InferenceTask)
            if filters:
                count_stmt = count_stmt.where(*filters)
            total = int(session.scalar(count_stmt) or 0)

            stmt = select(InferenceTask)
            if filters:
                stmt = stmt.where(*filters)
            if cursor is not None:
                c_dt = dt_from_ts(cursor[0])
                if c_dt is not None:
                    stmt = stmt.where(
                        tuple_(InferenceTask.created_at, InferenceTask.task_id) < (c_dt, cursor[1])
                    )
            stmt = stmt.order_by(InferenceTask.created_at.desc(), InferenceTask.task_id.desc())

            if page is not None and page_size is not None:
                safe_page = max(1, int(page))
                safe_size = max(1, min(200, int(page_size)))
                stmt = stmt.offset((safe_page - 1) * safe_size).limit(safe_size)
            elif limit is not None:
                stmt = stmt.limit(int(limit))

            rows = list(session.scalars(stmt).all())
            return rows, total

    def delete_task(self, task_id: str) -> Optional[List[str]]:
        with self._session_factory() as session:
            task = session.get(InferenceTask, task_id)
            if task is None:
                return None
            files = list(task.media_files or [])
            session.delete(task)
            session.commit()
            return files

    def queue_metrics(self) -> Dict[str, int]:
        with self._session_factory() as session:
            rows = session.execute(
                select(InferenceTask.status, func.count()).group_by(InferenceTask.status)
            ).all()
            counts = {str(st): int(cnt) for st, cnt in rows}
            total = sum(counts.values())
            return {
                "queued": counts.get("queued", 0),
                "running": counts.get("running", 0),
                "total": total,
            }


def serialize_task_row(
    task: InferenceTask,
    *,
    include_timeline: bool,
    current_boot_id: str,
    base_url: Optional[str],
    check_media_exists: Callable[[List[str]], bool],
    live_seq: Optional[int] = None,
) -> Dict[str, Any]:
    """将 ORM InferenceTask 行统一序列化为前端与 REST 接口标准字典，并动态计算临时媒体可下载态。"""
    import time
    from app.auth import refresh_result_urls, scoped_url

    created_ts = ts_from_dt(task.created_at) or time.time()
    started_ts = ts_from_dt(task.started_at)
    finished_ts = ts_from_dt(task.finished_at)
    cancel_ts = ts_from_dt(task.cancel_requested_at)

    elapsed_sec = float(task.elapsed_sec) if task.elapsed_sec is not None else None
    if elapsed_sec is None and started_ts is not None:
        end_ref = finished_ts if finished_ts is not None else time.time()
        elapsed_sec = round(max(0.0, end_ref - started_ts), 2)

    media_files = list(task.media_files or [])
    has_media = bool(task.has_ephemeral_media or media_files)
    media_available = bool(
        has_media
        and task.status == "succeeded"
        and (task.node_boot_id is None or task.node_boot_id == current_boot_id)
        and check_media_exists(media_files)
    )

    result_out = task.result_payload
    if result_out is not None and base_url is not None:
        if has_media and not media_available:
            # 历史已释放算力实例的临时媒体不再签发失效下载链接，保留结构化元数据供详情展示
            result_out = _strip_expired_media_urls(result_out)
        else:
            result_out = refresh_result_urls(result_out, base_url)

    error_obj: Optional[Dict[str, Any]] = None
    if task.error_code or task.error_message:
        error_obj = {
            "code": task.error_code or "execution_error",
            "message": task.error_message or "执行失败",
        }
        if task.error_details is not None:
            error_obj["details"] = task.error_details

    timeline: List[Dict[str, Any]] = []
    max_event_seq = 0
    if include_timeline:
        for ev in task.events:
            max_event_seq = max(max_event_seq, ev.seq)
            timeline.append(
                {
                    "ts": ts_from_dt(ev.created_at) or created_ts,
                    "elapsed_sec": float(ev.elapsed_sec or 0.0),
                    "stage": ev.stage,
                    "status": ev.status,
                    "message": ev.message,
                }
            )

    seq_val = live_seq if live_seq is not None else max_event_seq
    data: Dict[str, Any] = {
        "task_id": task.task_id,
        "node_boot_id": task.node_boot_id,
        "model": task.model_id,
        "mode": task.mode,
        "endpoint": task.endpoint,
        "status": task.status,
        "phase": task.phase,
        "seq": seq_val,
        "cancel_requested_at": cancel_ts,
        "engine_stopped_at": finished_ts if task.status in ("succeeded", "failed", "cancelled") else None,
        "heartbeat_at": time.time() if task.status in ("queued", "running") else finished_ts,
        "created_at": created_ts,
        "started_at": started_ts,
        "finished_at": finished_ts,
        "elapsed_sec": elapsed_sec,
        "params_summary": dict(task.params_summary or {}),
        "request_details": dict(task.request_details or {}),
        "timeline": timeline,
        "vram_snapshot": dict(task.vram_snapshot or {}),
        "has_ephemeral_media": has_media,
        "media_available": media_available if has_media else None,
        "media_files": media_files,
        "result": result_out,
        "error": error_obj,
    }
    if base_url is not None:
        data["poll_url"] = scoped_url(base_url, "tasks", task.task_id)
    return data


def _strip_expired_media_urls(result: Any) -> Any:
    if isinstance(result, list):
        return [_strip_expired_media_urls(x) for x in result]
    if not isinstance(result, dict):
        return result
    out = {k: _strip_expired_media_urls(v) for k, v in result.items()}
    if isinstance(out.get("filename"), str):
        for k in ("url", "video_url", "download_url"):
            if k in out:
                out[k] = None
    return out

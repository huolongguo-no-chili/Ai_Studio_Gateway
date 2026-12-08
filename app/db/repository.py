"""任务与时间线规范化数据仓库（确保非结构化媒体零入库、旧 SQLite 无缝迁入、主表毫秒级分页）。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import logging
from pathlib import Path
import re
import sqlite3
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlsplit, urlunsplit

from sqlalchemy import func, select, tuple_
from sqlalchemy.orm import Session, selectinload, sessionmaker

from app.db.models import GatewayNode, InferenceTask, TaskTimelineEvent

logger = logging.getLogger("gateway.db.repo")

# 兼容带任意参数（如 ;rate=16000;charset=utf-8）或空白的 Data-URI Base64
_DATA_URI_RE = re.compile(r"^\s*data:([^,]{0,160}?);base64\s*,(.*)$", re.DOTALL | re.IGNORECASE)
_RAW_B64_RE = re.compile(r"^[A-Za-z0-9+/=_-]+$")

# 语义上用于承载音视频/图像输入的字段名：凡非 http(s):// 或 /api/ URL 的字符串一律按内联媒体脱敏
_MEDIA_FIELD_KEYS = frozenset(
    {
        "audio",
        "audio_base64",
        "first_frame",
        "last_frame",
        "image",
        "image_base64",
        "video",
        "video_base64",
        "reference_images",
        "inline_preview",
    }
)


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


def _looks_like_raw_base64(val: str) -> bool:
    compact = re.sub(r"\s+", "", val)
    if len(compact) < 128:
        return False
    # 自然语言句子含大量空格或标点；若空白占比极低且全为 Base64 字符集则判定为 Base64 载荷
    if len(compact) < len(val) * 0.9:
        return False
    return bool(_RAW_B64_RE.fullmatch(compact))


def sanitize_structured_payload(
    obj: Any,
    *,
    strip_urls: bool = False,
    _key: str = "",
    _depth: int = 0,
) -> Any:
    """
    递归清洗入库 JSON 载荷，严格保障非结构化二进制媒体（图片/音视频流/任意长度 Base64）零字节入库：
    - 识别带任意 MIME 参数的 Data-URI、媒体字段内联 Base64 以及任意字段裸 Base64 并转为体积摘要；
    - strip_urls=True 时将临时文件 URL 归一化为无签名相对路径（出库时仅对同会话有效文件动态现签）。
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
            mime = m.group(1).strip() or "application/octet-stream"
            raw_b64 = re.sub(r"\s+", "", m.group(2))
            approx_kb = round(len(raw_b64) * 3 / 4 / 1024, 1)
            return f"<data-uri {mime} · base64 约 {approx_kb} KB>"

        low_head = obj[:220].lower()
        if ";base64," in low_head:
            idx = low_head.find(";base64,")
            raw_b64 = re.sub(r"\s+", "", obj[idx + 8 :])
            approx_kb = round(len(raw_b64) * 3 / 4 / 1024, 1)
            return f"<data-uri base64 · 约 {approx_kb} KB>"

        trimmed = obj.strip()
        is_url_like = trimmed.startswith(("http://", "https://", "/api/"))
        is_already_tag = trimmed.startswith("<") and trimmed.endswith(">")

        if _key in _MEDIA_FIELD_KEYS and trimmed and not is_url_like and not is_already_tag:
            compact = re.sub(r"\s+", "", trimmed)
            approx_kb = round(len(compact) * 3 / 4 / 1024, 2)
            return f"<base64 媒体载荷 · 约 {approx_kb} KB>"

        if not is_url_like and _looks_like_raw_base64(trimmed):
            compact = re.sub(r"\s+", "", trimmed)
            approx_kb = round(len(compact) * 3 / 4 / 1024, 1)
            return f"<base64 载荷 · 约 {approx_kb} KB>"

        if not strip_urls and is_url_like and "?" in trimmed:
            parsed = urlsplit(trimmed)
            return urlunsplit((parsed.scheme, parsed.netloc.rsplit("@", 1)[-1], parsed.path, "[redacted]", ""))

        if len(obj) > 16000:
            return f"{obj[:12000]}...（共 {len(obj)} 字符，超出单字段上限已截断）"
        return obj

    if isinstance(obj, dict):
        cleaned = {
            str(k): sanitize_structured_payload(
                v,
                strip_urls=strip_urls,
                _key=str(k).lower(),
                _depth=_depth + 1,
            )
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
        items = [
            sanitize_structured_payload(v, strip_urls=strip_urls, _key=_key, _depth=_depth + 1)
            for v in obj[:limit]
        ]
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
    """严格确保写入 PostgreSQL JSONB 字段的 UTF-8 体积低于表级 pg_column_size CHECK 约束。"""
    data: Dict[str, Any] = dict(obj) if isinstance(obj, dict) else {"value": obj}
    if _json_utf8_len(data) <= max_bytes:
        return data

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

    preview = _truncate_utf8_str(json.dumps(compacted, ensure_ascii=False, default=str), max_bytes - 256)
    return {"_storage_compacted": True, "summary_preview": preview}


class TaskRepository:
    """封装面向 PostgreSQL / SQLite 的规范化任务持久化访问。"""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def ensure_node_exists(
        self,
        boot_id: str,
        app_version: str = "5.0.0",
        *,
        status: str = "online",
    ) -> None:
        """幂等确保指定 boot_id 在 gateway_nodes 表中存在，保障外键引用完整。"""
        if not boot_id:
            return
        now = datetime.now(timezone.utc)
        with self._session_factory() as session:
            node = session.get(GatewayNode, boot_id)
            if node is None:
                session.add(
                    GatewayNode(
                        boot_id=boot_id,
                        gpu_name="legacy" if status == "offline" else "initializing",
                        vram_total_gb=0.0,
                        ram_total_gb=0.0,
                        public_origin=None,
                        app_version=app_version,
                        git_commit=None,
                        status=status,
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

    def touch_node_heartbeat(self, boot_id: str) -> None:
        if not boot_id:
            return
        now = datetime.now(timezone.utc)
        with self._session_factory() as session:
            node = session.get(GatewayNode, boot_id)
            if node is not None and node.status == "online":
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

    def recover_interrupted_tasks(
        self,
        current_boot_id: Optional[str] = None,
        *,
        heartbeat_ttl_sec: int = 90,
    ) -> List[str]:
        """
        将崩溃或已下线节点的未结束任务收敛为 gateway_restarted 终态；
        绝不误杀其他已正式上线且心跳鲜活的活跃网关节点的任务。
        """
        now = datetime.now(timezone.utc)
        stale_cutoff = now - timedelta(seconds=max(10, heartbeat_ttl_sec))
        recovered_ids: List[str] = []
        with self._session_factory() as session:
            stmt = (
                select(InferenceTask)
                .options(selectinload(InferenceTask.events))
                .where(InferenceTask.status.in_(("queued", "running")))
            )
            candidates = list(session.scalars(stmt).all())
            if not candidates:
                return []

            node_ids = {t.node_boot_id for t in candidates if t.node_boot_id}
            nodes_by_id: Dict[str, GatewayNode] = {}
            if node_ids:
                for n in session.scalars(select(GatewayNode).where(GatewayNode.boot_id.in_(node_ids))).all():
                    nodes_by_id[n.boot_id] = n

            for task in candidates:
                nb = task.node_boot_id
                if nb and current_boot_id and nb != current_boot_id:
                    owner = nodes_by_id.get(nb)
                    if (
                        owner is not None
                        and owner.status == "online"
                        and owner.gpu_name != "initializing"
                    ):
                        hb = owner.last_heartbeat_at
                        if hb is not None:
                            hb_utc = hb if hb.tzinfo is not None else hb.replace(tzinfo=timezone.utc)
                            if hb_utc >= stale_cutoff:
                                # 另一个在线实例心跳鲜活，仍在活跃运行该任务，严禁跨节点误标失败
                                continue
                        owner.status = "offline"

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
            if recovered_ids:
                session.commit()
        return recovered_ids

    def migrate_legacy_sqlite(self, legacy_db_path: Path) -> int:
        """
        自动将旧版 SQLite 单表 JSON 账本（tasks(id, data)）幂等清洗并迁入新版规范化三表：
        - 自动剥离旧记录中可能残留的 Base64 / 二进制载荷；
        - 拆分 timeline 写入 task_timeline_events；
        - 迁入完成后将旧表重命名为 tasks_migrated_v5，避免重复扫描并保留备份。
        """
        if not legacy_db_path.is_file():
            return 0
        try:
            conn = sqlite3.connect(str(legacy_db_path), timeout=10)
        except sqlite3.Error:
            return 0

        raw_rows: List[Tuple[str, str]] = []
        try:
            cur = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='tasks'"
            )
            if cur.fetchone() is None:
                conn.close()
                return 0
            col_names = {row[1] for row in conn.execute("PRAGMA table_info(tasks)").fetchall()}
            if not {"id", "data"}.issubset(col_names):
                conn.close()
                return 0
            raw_rows = list(conn.execute("SELECT id, data FROM tasks ORDER BY rowid").fetchall())
        except sqlite3.Error:
            conn.close()
            return 0

        if not raw_rows:
            try:
                conn.execute("ALTER TABLE tasks RENAME TO tasks_migrated_v5")
                conn.commit()
            except sqlite3.Error:
                pass
            conn.close()
            return 0

        legacy_boot_id = "legacy_sqlite_archive"
        self.ensure_node_exists(legacy_boot_id, status="offline")

        valid_models = {
            "minimax_h3",
            "flux3_klein",
            "hy_mt3",
            "qwen3_asr",
            "qwen3_aligner",
            "bs_roformer",
        }
        migrated_count = 0
        now_dt = datetime.now(timezone.utc)

        with self._session_factory() as session:
            existing_ids = set(
                session.scalars(
                    select(InferenceTask.task_id).where(
                        InferenceTask.task_id.in_([str(r[0]) for r in raw_rows if r[0]])
                    )
                ).all()
            )

            for row_id, raw_json in raw_rows:
                try:
                    rec = json.loads(raw_json)
                except (ValueError, TypeError):
                    continue
                if not isinstance(rec, dict):
                    continue
                tid = str(rec.get("task_id") or row_id or "").strip()
                model_id = str(rec.get("model") or "").strip()
                if not tid or tid in existing_ids or model_id not in valid_models:
                    continue

                mode = str(rec.get("mode") or "async")
                if mode not in ("sync", "async"):
                    mode = "async"
                st = str(rec.get("status") or "failed")
                interrupted = st in ("queued", "running")
                if interrupted or st not in ("succeeded", "failed", "cancelled"):
                    st = "failed"
                phase = str(rec.get("phase") or st)
                if interrupted:
                    phase = "failed"

                created_dt = dt_from_ts(rec.get("created_at")) or now_dt
                started_dt = dt_from_ts(rec.get("started_at"))
                finished_dt = dt_from_ts(rec.get("finished_at")) or (now_dt if interrupted else None)
                cancel_dt = dt_from_ts(rec.get("cancel_requested_at"))

                elapsed_sec: Optional[float] = None
                if started_dt is not None and finished_dt is not None:
                    elapsed_sec = round(max(0.0, (finished_dt - started_dt).total_seconds()), 2)

                clean_summary = sanitize_structured_payload(rec.get("params_summary") or {})
                raw_clean_req = sanitize_structured_payload(rec.get("request_details") or {})
                clean_req = enforce_json_byte_budget(
                    raw_clean_req if isinstance(raw_clean_req, dict) else {},
                    46000,
                    is_result=False,
                )

                clean_res: Optional[Dict[str, Any]] = None
                if rec.get("result") is not None:
                    sanitized_res = sanitize_structured_payload(rec.get("result"), strip_urls=True)
                    clean_res = enforce_json_byte_budget(
                        sanitized_res if isinstance(sanitized_res, dict) else {"value": sanitized_res},
                        210000,
                        is_result=True,
                    )

                media_files = [
                    str(f) for f in (rec.get("output_files") or []) if isinstance(f, str) and f
                ]
                err_dict = rec.get("error") if isinstance(rec.get("error"), dict) else {}
                err_code = "gateway_restarted" if interrupted else err_dict.get("code")
                err_msg = (
                    "网关已升级重启，先前未结束的旧任务已中断"
                    if interrupted
                    else err_dict.get("message")
                )
                err_details = (
                    sanitize_structured_payload(err_dict.get("details"))
                    if err_dict.get("details") is not None
                    else None
                )
                clean_snap = sanitize_structured_payload(rec.get("vram_snapshot") or {})

                task_obj = InferenceTask(
                    task_id=tid,
                    node_boot_id=legacy_boot_id,
                    model_id=model_id,
                    mode=mode,
                    endpoint=str(rec.get("endpoint") or ""),
                    status=st,
                    phase=phase,
                    idempotency_key=rec.get("request_key") or None,
                    request_fingerprint=rec.get("fingerprint") or None,
                    params_summary=clean_summary if isinstance(clean_summary, dict) else {},
                    request_details=clean_req,
                    result_payload=clean_res,
                    has_ephemeral_media=bool(media_files),
                    media_files=media_files,
                    vram_snapshot=clean_snap if isinstance(clean_snap, dict) else {},
                    error_code=str(err_code) if err_code else None,
                    error_message=str(err_msg) if err_msg else None,
                    error_details=err_details,
                    created_at=created_dt,
                    started_at=started_dt,
                    cancel_requested_at=cancel_dt,
                    finished_at=finished_dt,
                    elapsed_sec=elapsed_sec,
                )
                session.add(task_obj)
                session.flush()

                raw_tl = rec.get("timeline") if isinstance(rec.get("timeline"), list) else []
                seq_num = 0
                for ev in raw_tl:
                    if not isinstance(ev, dict):
                        continue
                    seq_num += 1
                    ev_status = str(ev.get("status") or "info")
                    if ev_status not in ("info", "ok", "warn", "err"):
                        ev_status = "info"
                    session.add(
                        TaskTimelineEvent(
                            task_id=tid,
                            seq=seq_num,
                            stage=str(ev.get("stage") or "历史记录"),
                            status=ev_status,
                            message=str(ev.get("message") or ""),
                            elapsed_sec=round(max(0.0, float(ev.get("elapsed_sec") or 0.0)), 2),
                            created_at=dt_from_ts(ev.get("ts")) or created_dt,
                        )
                    )
                if interrupted:
                    seq_num += 1
                    session.add(
                        TaskTimelineEvent(
                            task_id=tid,
                            seq=seq_num,
                            stage="执行中断",
                            status="err",
                            message=str(err_msg),
                            elapsed_sec=0.0,
                            created_at=now_dt,
                        )
                    )

                existing_ids.add(tid)
                migrated_count += 1

            session.commit()

        try:
            conn.execute("DROP TABLE IF EXISTS tasks_migrated_v5")
            conn.execute("ALTER TABLE tasks RENAME TO tasks_migrated_v5")
            conn.commit()
        except sqlite3.Error:
            logger.warning("重命名已迁移旧 SQLite 表失败 %s", legacy_db_path, exc_info=True)
        finally:
            conn.close()

        if migrated_count:
            logger.info("已从旧版 SQLite 账本无缝迁入 %d 条历史任务至新数据库", migrated_count)
        return migrated_count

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
                request_details=clean_details,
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
            task.result_payload = clean_result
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
    """
    将 ORM InferenceTask 行统一序列化为前端与 REST 接口标准字典：
    - 仅当 `task.node_boot_id == current_boot_id` 且本地文件存在时 `media_available=True` 并签发短期下载链接；
    - 任何旧算力会话（`node_boot_id != current_boot_id` 或 `node_boot_id is None`）一律剥离下载 URL 置为 None。
    """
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
        and bool(task.node_boot_id)
        and task.node_boot_id == current_boot_id
        and check_media_exists(media_files)
    )

    result_out = task.result_payload
    if result_out is not None:
        if has_media and not media_available:
            # 无条件剥离旧算力会话或已失效临时媒体的一切下载链接，绝不跨会话泄漏下载直链
            result_out = _strip_expired_media_urls(result_out)
        elif base_url is not None:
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

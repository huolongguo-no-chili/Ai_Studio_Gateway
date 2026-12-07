"""统一任务队列与全链路过程记录管理器（同时追踪异步队列与同步调用）。"""

from __future__ import annotations

import contextvars
import hashlib
import json
import logging
import shutil
import sqlite3
from pathlib import Path
import os
import re
import threading
import time
import uuid
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from app.config import settings
from app.errors import GatewayError

logger = logging.getLogger("gateway.tasks")


request_resources = contextvars.ContextVar("gateway_request_resources", default=None)


def idempotency_key(request):
    return request.headers.get("Idempotency-Key") or request.headers.get("X-Idempotency-Key")


def register_upload(path):
    bag = request_resources.get()
    if bag is not None:
        bag["uploads"].append(str(path))


def discard_paths(paths):
    remaining = []
    for path in paths:
        try:
            Path(path).unlink(missing_ok=True)
        except OSError:
            logger.warning("任务文件暂时无法清理 %s", path, exc_info=True)
            remaining.append(str(path))
    return remaining


class TaskCancelledError(Exception):
    """用户手动停止任务时抛出的受控中断信号。"""


_DATA_URI_RE = re.compile(r"^data:([^;,]+);base64,(.+)$", re.DOTALL)
_RAW_B64_RE = re.compile(r"^[A-Za-z0-9+/=_-]+$")


def sanitize_request_details(obj: Any, _depth: int = 0) -> Any:
    """
    递归清洗请求参数以便完整展示在任务详情中：
    - 保留全部业务超参、文件名与结构；
    - 自动将 Base64 / Data-URI 二进制媒体载荷脱敏为体积摘要，避免撑爆响应体积；
    - 对极长文本适度折叠并标注总字数。
    """
    if _depth > 8:
        return str(obj)[:200]
    if obj is None or isinstance(obj, (bool, int, float)):
        return obj
    if isinstance(obj, str):
        m = _DATA_URI_RE.match(obj)
        if m:
            mime = m.group(1)
            raw_b64 = m.group(2)
            approx_kb = round(len(raw_b64) * 3 / 4 / 1024, 1)
            return f"<data-uri {mime} · base64 约 {approx_kb} KB>"
        if len(obj) > 512 and _RAW_B64_RE.match(obj[:512]):
            approx_kb = round(len(obj) * 3 / 4 / 1024, 1)
            return f"<base64 数据 · 约 {approx_kb} KB>"
        if obj.startswith(("http://", "https://", "/api/")) and "?" in obj:
            from urllib.parse import urlsplit, urlunsplit

            url = urlsplit(obj)
            return urlunsplit((url.scheme, url.netloc.rsplit("@", 1)[-1], url.path, "[redacted]", ""))
        if len(obj) > 2000:
            return f"{obj[:1500]}...（共 {len(obj)} 字符，已折叠）"
        return obj
    if isinstance(obj, dict):
        return {str(k): sanitize_request_details(v, _depth + 1) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        items = [sanitize_request_details(v, _depth + 1) for v in obj[:60]]
        if len(obj) > 60:
            items.append(f"...（其余 {len(obj) - 60} 项已省略）")
        return items
    return str(obj)[:300]


def _capture_resource_snapshot() -> Dict[str, Any]:
    """实时采集当前 GPU 显存、算力利用率与系统内存快照（跳过微缓存确保前后对比精确）。"""
    try:
        from app.core.vram_manager import vram_manager

        gpu = vram_manager.get_gpu_stats(force=True)
        ram = vram_manager.get_ram_stats(force=True)
        return {
            "ts": round(time.time(), 3),
            "gpu_name": gpu.get("gpu_name"),
            "vram_used_gb": gpu.get("vram_used_gb", 0.0),
            "vram_total_gb": gpu.get("vram_total_gb", 0.0),
            "gpu_utilization_pct": gpu.get("gpu_utilization_pct", 0.0),
            "ram_used_gb": ram.get("ram_used_gb", 0.0),
            "ram_total_gb": ram.get("ram_total_gb", 0.0),
            "resident_model": vram_manager.resident_model,
            "vram_models": vram_manager.vram_models,
            "ram_models": vram_manager.ram_models,
        }
    except Exception:
        return {}


@dataclass
class TaskRecord:
    """单个推理任务（异步或同步）的完整生命周期、请求参数与过程日志记录。"""

    task_id: str
    model: str
    mode: str = "async"  # async | sync
    endpoint: Optional[str] = None
    status: str = "queued"  # queued | running | succeeded | failed
    created_at: float = field(default_factory=time.time)
    started_at: Optional[float] = None
    finished_at: Optional[float] = None
    params_summary: Dict[str, Any] = field(default_factory=dict)
    request_details: Dict[str, Any] = field(default_factory=dict)
    timeline: List[Dict[str, Any]] = field(default_factory=list)
    vram_snapshot: Dict[str, Any] = field(default_factory=dict)
    result: Optional[Dict[str, Any]] = None
    error: Optional[Dict[str, Any]] = None
    output_files: List[str] = field(default_factory=list)
    cancel_event: threading.Event = field(default_factory=threading.Event, repr=False)
    cancel_hook: Optional[Callable[[], None]] = field(default=None, repr=False)

    phase: str = "queued"
    seq: int = 0
    cancel_requested_at: Optional[float] = None
    engine_stopped_at: Optional[float] = None
    uploads: list = field(default_factory=list, repr=False)
    future: Any = field(default=None, repr=False)
    request_key: Optional[str] = None
    fingerprint: Optional[str] = None
    generations: dict = field(default_factory=dict)
    publishing: list = field(default_factory=list)
    cleanup_pending: bool = False

    def append_event(self, stage: str, message: str, status: str = "info") -> None:
        self.seq += 1
        if len(self.timeline) >= 120:
            self.timeline.pop(1)
        now = time.time()
        self.timeline.append(
            {
                "ts": round(now, 3),
                "elapsed_sec": round(max(0.0, now - self.created_at), 2),
                "stage": stage,
                "status": status,
                "message": message,
            }
        )

    def to_dict(self, base_url: Optional[str] = None) -> Dict[str, Any]:
        elapsed_sec: Optional[float] = None
        if self.started_at is not None:
            end_ts = self.finished_at if self.finished_at is not None else time.time()
            elapsed_sec = round(max(0.0, end_ts - self.started_at), 2)
        data: Dict[str, Any] = {
            "task_id": self.task_id,
            "model": self.model,
            "mode": self.mode,
            "endpoint": self.endpoint,
            "status": self.status,
            "phase": self.phase,
            "seq": self.seq,
            "cancel_requested_at": self.cancel_requested_at,
            "engine_stopped_at": self.engine_stopped_at,
            "heartbeat_at": time.time() if self.status in ("queued", "running") else self.finished_at,
            "created_at": self.created_at,
            "started_at": round(self.started_at, 3) if self.started_at else None,
            "finished_at": round(self.finished_at, 3) if self.finished_at else None,
            "elapsed_sec": elapsed_sec,
            "params_summary": self.params_summary,
            "request_details": self.request_details,
            "timeline": list(self.timeline),
            "vram_snapshot": dict(self.vram_snapshot),
            "result": self.result,
            "error": self.error,
        }
        if base_url is not None:
            from app.auth import scoped_url, refresh_result_urls

            data["poll_url"] = scoped_url(base_url, "tasks", self.task_id)
            data["result"] = refresh_result_urls(self.result, base_url)
        return data


class TaskManager:
    """
    基于单卡串行执行队列的统一任务管理器。
    - 异步请求按 FIFO 串行调度，显存零抖动；
    - 同步请求同样自动生成审计记录与全过程时间线，方便在任务队列中统一回看。
    """

    def __init__(self, max_workers: int = 1) -> None:
        self._lock = threading.RLock()
        self._db = None
        self._max_workers = max_workers
        self._closed = False
        self._tasks: "OrderedDict[str, TaskRecord]" = OrderedDict()
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="gpu-worker")

    def open_ledger(self, path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            if self._closed:
                self._executor = ThreadPoolExecutor(
                    max_workers=self._max_workers, thread_name_prefix="gpu-worker"
                )
                self._closed = False
            self._tasks.clear()
            self._db = sqlite3.connect(path, check_same_thread=False)
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute("CREATE TABLE IF NOT EXISTS tasks (id TEXT PRIMARY KEY,data TEXT NOT NULL)")
            for (raw,) in self._db.execute("SELECT data FROM tasks ORDER BY rowid").fetchall():
                rec = TaskRecord(**json.loads(raw))
                self._tasks[rec.task_id] = rec
                interrupted = rec.status in ("queued", "running")
                if interrupted or rec.cleanup_pending or rec.publishing:
                    self._cleanup(rec)
                    self._discard_unpublished(rec)
                    if interrupted:
                        rec.status = rec.phase = "failed"
                        rec.finished_at = time.time()
                        rec.error = dict(code="gateway_restarted", message="网关已重启，先前的任务已中断")
                        rec.append_event("执行中断", rec.error["message"], "err")
                    self._save(rec)
            self._prune_locked()

    def _save(self, rec):
        if self._db:
            data = {k: v for k, v in vars(rec).items() if k not in ("cancel_event", "cancel_hook", "future")}
            self._db.execute(
                "INSERT INTO tasks VALUES(?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data",
                (rec.task_id, json.dumps(data, ensure_ascii=False)),
            )
            self._db.commit()

    def _forget(self, tid):
        self._tasks.pop(tid, None)
        if self._db:
            self._db.execute("DELETE FROM tasks WHERE id=?", (tid,))
            self._db.commit()

    def output_dir(self, tid):
        folder = settings.tmp_dir / "tasks" / tid
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def _cleanup(self, rec):
        rec.uploads = discard_paths(rec.uploads)
        folder = settings.tmp_dir / "tasks" / rec.task_id
        rec.cleanup_pending = bool(rec.uploads)
        try:
            shutil.rmtree(folder)
        except FileNotFoundError:
            pass
        except OSError:
            rec.cleanup_pending = True
            logger.warning("任务暂存目录待清理 %s", folder, exc_info=True)

    @staticmethod
    def _discard_unpublished(rec):
        remaining = []
        for name in rec.publishing:
            if Path(name).name != name or rec.task_id not in name:
                continue
            paths = (
                settings.output_dir / name,
                settings.output_dir / ("." + rec.task_id + "-" + name + ".part"),
            )
            if discard_paths(paths):
                remaining.append(name)
        rec.publishing = remaining

    def _prune_locked(self) -> None:
        """超出历史上限时淘汰最早结束的任务。"""
        limit = settings.max_tasks_history
        while len(self._tasks) > limit:
            evict_id = None
            for tid, rec in self._tasks.items():
                if rec.status in ("succeeded", "failed", "cancelled") and not (
                    rec.publishing or rec.cleanup_pending
                ):
                    evict_id = tid
                    break
            if evict_id is None:
                break
            self._forget(evict_id)

    def is_cancelled(self, task_id: Optional[str]) -> bool:
        """检查指定任务是否已收到用户停止信号。"""
        if not task_id:
            return False
        with self._lock:
            rec = self._tasks.get(task_id)
            return bool(rec is not None and (rec.cancel_event.is_set() or rec.status == "cancelled"))

    def check_cancelled(self, task_id: Optional[str]) -> None:
        """若任务已被手动停止，立刻抛出 TaskCancelledError 中止执行。"""
        if self.is_cancelled(task_id):
            raise TaskCancelledError("任务已被用户手动停止")

    def set_cancel_hook(self, task_id: Optional[str], hook: Optional[Callable[[], None]]) -> None:
        """为正在执行的推理任务注册即时中断钩子（如 ComfyUI /interrupt）。"""
        if not task_id:
            return
        with self._lock:
            rec = self._tasks.get(task_id)
            if rec is None or rec.status != "running":
                return
            rec.cancel_hook = hook
            if hook and rec.cancel_event.is_set():
                rec.cancel_hook = None
            else:
                return
        hook()

    def cancel(self, task_id, base_url=None):
        with self._lock:
            rec = self._tasks.get(task_id)
            if rec is None:
                raise GatewayError("task_not_found", "任务不存在", status_code=404)
            if rec.status not in ("queued", "running") or rec.cancel_event.is_set():
                return rec.to_dict(base_url)
            rec.cancel_event.set()
            rec.cancel_requested_at = time.time()
            hook, rec.cancel_hook = rec.cancel_hook, None
            if rec.status == "queued":
                if rec.future:
                    rec.future.cancel()
                rec.status = rec.phase = "cancelled"
                rec.finished_at = rec.engine_stopped_at = time.time()
            else:
                rec.phase = "cancelling"
            rec.append_event(
                "停止任务", "已取消排队" if rec.status == "cancelled" else "等待引擎确认停止", "warn"
            )
            self._save(rec)
            result = rec.to_dict(base_url)
        if result["status"] == "cancelled":
            self._cleanup(rec)
            with self._lock:
                self._save(rec)
        if hook:
            threading.Thread(target=hook, name="stop-" + task_id, daemon=True).start()
        return result

    def add_event(
        self,
        task_id: Optional[str],
        stage: str,
        message: str,
        status: str = "info",
    ) -> None:
        """线程安全地向指定任务追加执行过程事件。"""
        if not task_id:
            return
        with self._lock:
            rec = self._tasks.get(task_id)
            if rec is not None:
                rec.append_event(stage=stage, message=message, status=status)

    def _admit(self, model, fn, summary, endpoint, details, mode):
        from app.core.vram_manager import vram_manager

        details = details or {}
        bag = request_resources.get() or {}
        key = bag.get("key")
        uploads = list(bag.get("uploads", []))
        fingerprint = None
        if key:
            digest = hashlib.sha256(json.dumps([endpoint, details], sort_keys=True).encode())
            for name in uploads:
                with open(name, "rb") as stream:
                    digest.update(hashlib.file_digest(stream, "sha256").digest())
            fingerprint = digest.hexdigest()

        def previous():
            if key:
                for other in reversed(self._tasks.values()):
                    if other.request_key == key:
                        if other.fingerprint != fingerprint:
                            raise GatewayError(
                                "idempotency_conflict", "相同幂等键的输入不同", status_code=409
                            )
                        return other

        with self._lock:
            rec = previous()
            if rec:
                return rec
        mids = vram_manager.require_ready(model, details)
        with self._lock:
            rec = previous()
            if rec:
                return rec
            rec = TaskRecord(
                task_id=uuid.uuid4().hex,
                model=model,
                mode=mode,
                endpoint=endpoint,
                params_summary=summary or {},
                request_details=sanitize_request_details(details),
                uploads=uploads,
                request_key=key,
                fingerprint=fingerprint,
                generations=vram_manager.generations(mids),
            )
            rec.append_event("等待调度", "等待单卡执行权")
            self._tasks[rec.task_id] = rec
            self._save(rec)
            self._prune_locked()
            rec.future = self._executor.submit(self._run, rec, fn, mids)
            if "uploads" in bag:
                bag["uploads"].clear()
            return rec

    def submit(self, model, fn, params_summary=None, base_url=None, endpoint=None, request_details=None):
        rec = self._admit(model, fn, params_summary, endpoint, request_details, "async")
        with self._lock:
            return rec.to_dict(base_url)

    def record_sync(self, model, fn, params_summary=None, endpoint=None, request_details=None):
        rec = self._admit(model, fn, params_summary, endpoint, request_details, "sync")
        if rec.future:
            from concurrent.futures import CancelledError

            try:
                rec.future.result()
            except CancelledError:
                pass
        if rec.status == "succeeded":
            from app.auth import refresh_result_urls

            return refresh_result_urls(rec.result, None)
        err = rec.error or {}
        raise GatewayError(
            err.get("code", "task_cancelled"),
            err.get("message", "任务已停止"),
            status_code=err.get("status_code", 409),
            details=err.get("details"),
        )

    def _run(self, rec, fn, mids):
        from app.core.vram_manager import vram_manager
        from app.core.model_cache import disk_sync_manager

        prepared = []

        def check():
            if rec.cancel_event.is_set():
                raise TaskCancelledError("任务已停止")

        try:
            with vram_manager.execution_slot(check), disk_sync_manager.hold(*mids):
                vram_manager.require_ready(rec.model, rec.request_details)
                with self._lock:
                    check()
                    rec.started_at = time.time()
                    rec.status = rec.phase = "running"
                    rec.append_event("取得执行权", "已复核权重驻留及依赖")
                    self._save(rec)
                rec.vram_snapshot["before"] = _capture_resource_snapshot()
                if vram_manager.generations(mids) != rec.generations:
                    raise GatewayError(
                        "residency_changed", "排队期间模型实例已变化，请重新提交", status_code=409
                    )
                measurement = {}
                rec.vram_snapshot["workload"] = measurement
                with vram_manager.inference_budget(rec.model, rec.request_details, measurement):
                    result = fn(rec.task_id)
                check()
                files = self._extract_output_files(result)
                if files:
                    if any(Path(name).name != name or rec.task_id not in name for name in files):
                        raise ValueError("产物缺少任务归属")
                    settings.output_dir.mkdir(exist_ok=True, parents=True)
                    with self._lock:
                        rec.publishing = files
                        self._save(rec)
                for name in files:
                    pending = settings.output_dir / ("." + rec.task_id + "-" + name + ".part")
                    prepared.append((pending, settings.output_dir / name))
                    shutil.copyfile(self.output_dir(rec.task_id) / name, pending)
                    check()
                rec.vram_snapshot["after"] = _capture_resource_snapshot()
                self._cleanup(rec)
                for pending, target in prepared:
                    check()
                    os.replace(pending, target)
                with self._lock:
                    check()
                    rec.publishing = []
                    from app.auth import refresh_result_urls

                    rec.result = refresh_result_urls(result, None, for_storage=True)
                    rec.output_files = files
                    rec.finished_at = rec.engine_stopped_at = time.time()
                    rec.status = rec.phase = "succeeded"
                    rec.cancel_hook = None
                    rec.append_event("完成", "产物已发布", "ok")
                    if rec.cleanup_pending:
                        rec.append_event("暂存清理", "仍有文件待清理", "warn")
                    self._save(rec)
        except Exception as exc:
            with self._lock:
                if rec.status == "cancelled":
                    return
            self._cleanup(rec)
            self._discard_unpublished(rec)
            from app.core.vram_manager import _is_oom_error

            oom = _is_oom_error(exc)
            details = vram_manager._holders() if oom else getattr(exc, "details", None)
            with self._lock:
                if rec.status == "cancelled":
                    return
                stopped = rec.cancel_event.is_set() or isinstance(exc, TaskCancelledError)
                rec.status = rec.phase = "cancelled" if stopped else "failed"
                rec.finished_at = rec.engine_stopped_at = time.time()
                rec.cancel_hook = None
                rec.error = dict(
                    code="task_cancelled"
                    if stopped
                    else "out_of_memory"
                    if oom
                    else getattr(exc, "code", "execution_error"),
                    message="任务已停止" if stopped else str(getattr(exc, "message", exc)),
                    status_code=409 if stopped or oom else getattr(exc, "status_code", 500),
                    details=details,
                )
                rec.append_event("执行结束", rec.error["message"], "warn" if stopped else "err")
                if rec.publishing or rec.cleanup_pending:
                    rec.append_event("暂存清理", "未完成清理的产物保留隔离，重启后继续清理", "warn")
                self._save(rec)

    def enqueue_resource(self, fn, models=()):
        from app.core.model_cache import disk_sync_manager

        lease = disk_sync_manager.hold(*models)
        lease.__enter__()
        try:
            future = self._executor.submit(fn)
        except BaseException:
            lease.__exit__(None, None, None)
            raise
        future.add_done_callback(lambda _: lease.__exit__(None, None, None))
        return future

    def progress_tick(self, tid):
        with self._lock:
            rec = self._tasks.get(tid)
            if rec is not None and rec.status == "running":
                rec.seq += 1

    @staticmethod
    def _extract_output_files(result: Optional[Dict[str, Any]]) -> List[str]:
        """收集任务生成的输出文件名，供清理时按需删除。"""
        if not isinstance(result, dict):
            return []
        files: List[str] = []
        if isinstance(result.get("filename"), str):
            files.append(result["filename"])
        for key in ("images", "stems"):
            items = result.get(key)
            if isinstance(items, list):
                for item in items:
                    if isinstance(item, dict) and isinstance(item.get("filename"), str):
                        files.append(item["filename"])
        return files

    def known_key(self, key):
        if not key:
            return False
        with self._lock:
            return any(rec.request_key == key for rec in self._tasks.values())

    def is_publishing(self, name):
        with self._lock:
            return any(name in rec.publishing for rec in self._tasks.values())

    def get(self, task_id: str, base_url: Optional[str] = None) -> Dict[str, Any]:
        """获取单个任务详情（含完整请求参数、过程时间线与资源快照）。"""
        with self._lock:
            rec = self._tasks.get(task_id)
            if rec is None:
                raise GatewayError(
                    code="task_not_found",
                    message=f"任务不存在: {task_id}",
                    status_code=404,
                )
            return rec.to_dict(base_url=base_url)

    def list_tasks(
        self,
        model: Optional[str] = None,
        status: Optional[str] = None,
        limit: Optional[int] = 50,
        base_url: Optional[str] = None,
        active=False,
        cursor=None,
    ) -> List[Dict[str, Any]]:
        """按创建时间倒序列出任务。"""
        with self._lock:
            records = sorted(self._tasks.values(), key=lambda r: (r.created_at, r.task_id), reverse=True)
            items: List[Dict[str, Any]] = []
            if cursor:
                records = [r for r in records if (r.created_at, r.task_id) < cursor]
            for rec in records:
                if active and rec.status not in ("queued", "running"):
                    continue
                if model and rec.model != model:
                    continue
                if status and rec.status != status:
                    continue
                item = rec.to_dict(base_url=base_url)
                if rec.status == "running":
                    from app.core.vram_manager import vram_manager

                    item["progress"] = vram_manager.get_task_progress(rec.task_id)
                items.append(item)
                if limit is not None and len(items) >= limit:
                    break
            return items

    def delete(self, task_id: str, delete_files: bool = False) -> Dict[str, Any]:
        """清理任务记录（运行中或排队中任务不允许直接删除）。"""
        with self._lock:
            rec = self._tasks.get(task_id)
            if rec is None:
                raise GatewayError(
                    code="task_not_found",
                    message=f"任务不存在: {task_id}",
                    status_code=404,
                )
            if rec.status in ("queued", "running"):
                raise GatewayError(
                    code="task_active",
                    message="排队或运行中的任务不可删除",
                    status_code=409,
                )
            if rec.publishing or rec.cleanup_pending:
                raise GatewayError(
                    "cleanup_pending", "暂存文件仍在隔离，恢复清理后可删除记录", status_code=409
                )
            files_to_remove = list(rec.output_files)
            self._forget(task_id)

        removed_files: List[str] = []
        if delete_files:
            for fname in files_to_remove:
                safe_path = settings.output_dir / os.path.basename(fname)
                if safe_path.exists():
                    try:
                        safe_path.unlink()
                        removed_files.append(fname)
                    except OSError:
                        pass

        return {"deleted": task_id, "removed_files": removed_files}

    def queue_metrics(self) -> Dict[str, int]:
        """返回任务队列统计，用于系统健康接口。"""
        with self._lock:
            queued = sum(1 for r in self._tasks.values() if r.status == "queued")
            running = sum(1 for r in self._tasks.values() if r.status == "running")
            total = len(self._tasks)
        return {"queued": queued, "running": running, "total": total}

    def shutdown(self) -> None:
        with self._lock:
            records = list(self._tasks.values())
        for rec in records:
            if rec.status in ("queued", "running"):
                self.cancel(rec.task_id)
        self._executor.shutdown(wait=True, cancel_futures=True)
        with self._lock:
            if self._db:
                self._db.close()
            self._db = None
            self._closed = True


task_manager = TaskManager(max_workers=1)

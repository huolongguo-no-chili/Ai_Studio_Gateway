"""统一任务队列与全链路过程记录管理器（同时追踪异步队列与同步调用）。"""

from __future__ import annotations

import logging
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
        if len(obj) > 2000:
            return f"{obj[:1500]}...（共 {len(obj)} 字符，已折叠）"
        return obj
    if isinstance(obj, dict):
        return {
            str(k): sanitize_request_details(v, _depth + 1)
            for k, v in obj.items()
        }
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

    def append_event(self, stage: str, message: str, status: str = "info") -> None:
        if len(self.timeline) >= 120:
            return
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
            "created_at": round(self.created_at, 3),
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
        if base_url:
            data["poll_url"] = f"{base_url.rstrip('/')}/api/v1/tasks/{self.task_id}"
        return data


class TaskManager:
    """
    基于单卡串行执行队列的统一任务管理器。
    - 异步请求按 FIFO 串行调度，显存零抖动；
    - 同步请求同样自动生成审计记录与全过程时间线，方便在任务队列中统一回看。
    """

    def __init__(self, max_workers: int = 1) -> None:
        self._lock = threading.Lock()
        self._tasks: "OrderedDict[str, TaskRecord]" = OrderedDict()
        self._executor = ThreadPoolExecutor(
            max_workers=max_workers, thread_name_prefix="gpu-worker"
        )

    def _prune_locked(self) -> None:
        """超出历史上限时淘汰最早结束的任务。"""
        limit = settings.max_tasks_history
        while len(self._tasks) > limit:
            evict_id = None
            for tid, rec in self._tasks.items():
                if rec.status in ("succeeded", "failed", "cancelled"):
                    evict_id = tid
                    break
            if evict_id is None:
                break
            self._tasks.pop(evict_id, None)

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

    def set_cancel_hook(
        self, task_id: Optional[str], hook: Optional[Callable[[], None]]
    ) -> None:
        """为正在执行的推理任务注册即时中断钩子（如 ComfyUI /interrupt）。"""
        if not task_id:
            return
        already_cancelled = False
        with self._lock:
            rec = self._tasks.get(task_id)
            if rec is not None:
                rec.cancel_hook = hook
                already_cancelled = rec.cancel_event.is_set() and hook is not None
        if already_cancelled and hook is not None:
            try:
                hook()
            except Exception:
                pass

    def cancel(self, task_id: str, base_url: Optional[str] = None) -> Dict[str, Any]:
        """手动停止排队中或运行中的任务。"""
        hook_to_call: Optional[Callable[[], None]] = None
        with self._lock:
            rec = self._tasks.get(task_id)
            if rec is None:
                raise GatewayError(
                    code="task_not_found",
                    message=f"任务不存在: {task_id}",
                    status_code=404,
                )
            if rec.status == "queued":
                rec.cancel_event.set()
                rec.status = "cancelled"
                rec.finished_at = time.time()
                rec.error = {"code": "task_cancelled", "message": "已手动取消排队任务", "details": None}
                rec.append_event(
                    stage="已手动停止",
                    status="warn",
                    message="任务在排队阶段已手动取消，不会执行",
                )
                return rec.to_dict(base_url=base_url)
            if rec.status == "running":
                if not rec.cancel_event.is_set():
                    rec.cancel_event.set()
                    rec.append_event(
                        stage="请求停止",
                        status="warn",
                        message="已下发中断信号，正在停止当前推理并释放执行权...",
                    )
                hook_to_call = rec.cancel_hook
                snap = rec.to_dict(base_url=base_url)
            else:
                return rec.to_dict(base_url=base_url)

        if hook_to_call is not None:
            threading.Thread(target=hook_to_call, daemon=True, name=f"cancel-{task_id}").start()
        return snap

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

    def submit(
        self,
        model: str,
        fn: Callable[[str], Dict[str, Any]],
        params_summary: Optional[Dict[str, Any]] = None,
        base_url: Optional[str] = None,
        endpoint: Optional[str] = None,
        request_details: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """提交异步任务并立即返回排队句柄。"""
        task_id = uuid.uuid4().hex[:12]
        clean_details = sanitize_request_details(request_details or params_summary or {})
        record = TaskRecord(
            task_id=task_id,
            model=model,
            mode="async",
            endpoint=endpoint,
            status="queued",
            params_summary=params_summary or {},
            request_details=clean_details if isinstance(clean_details, dict) else {"payload": clean_details},
        )
        record.append_event(
            stage="接收请求",
            status="info",
            message=f"异步任务已入队，等待单卡调度执行（{endpoint or model}）",
        )
        with self._lock:
            self._tasks[task_id] = record
            self._prune_locked()

        def _runner() -> None:
            with self._lock:
                rec = self._tasks.get(task_id)
                if rec is None or rec.cancel_event.is_set() or rec.status == "cancelled":
                    if rec is not None and rec.status != "cancelled":
                        rec.status = "cancelled"
                        rec.finished_at = time.time()
                    return
            before_snap = _capture_resource_snapshot()
            with self._lock:
                rec = self._tasks.get(task_id)
                if rec is None or rec.cancel_event.is_set() or rec.status == "cancelled":
                    return
                rec.status = "running"
                rec.started_at = time.time()
                if before_snap:
                    rec.vram_snapshot["before"] = before_snap
                wait_sec = round(max(0.0, rec.started_at - rec.created_at), 2)
                v_info = (
                    f"显存 {before_snap.get('vram_used_gb', 0)}/{before_snap.get('vram_total_gb', 0)} GB · "
                    f"内存 {before_snap.get('ram_used_gb', 0)}/{before_snap.get('ram_total_gb', 0)} GB"
                    if before_snap
                    else ""
                )
                rec.append_event(
                    stage="开始调度",
                    status="info",
                    message=f"已获取工作线程执行权（排队 {wait_sec}s）" + (f" · {v_info}" if v_info else ""),
                )
            try:
                self.check_cancelled(task_id)
                result = fn(task_id)
                self.check_cancelled(task_id)
                output_files = self._extract_output_files(result)
                after_snap = _capture_resource_snapshot()
                with self._lock:
                    rec = self._tasks.get(task_id)
                    if rec is not None:
                        rec.cancel_hook = None
                        rec.status = "succeeded"
                        rec.finished_at = time.time()
                        rec.result = result
                        rec.output_files = output_files
                        if after_snap:
                            rec.vram_snapshot["after"] = after_snap
                        run_sec = round(max(0.0, rec.finished_at - (rec.started_at or rec.created_at)), 2)
                        tail = (
                            f"产出 {len(output_files)} 个媒体文件"
                            if output_files
                            else "已生成结构化输出"
                        )
                        rec.append_event(
                            stage="执行完成",
                            status="ok",
                            message=f"任务执行成功（推理耗时 {run_sec}s，{tail}）",
                        )
            except TaskCancelledError as exc:
                logger.info("任务 %s (%s) 已手动停止", task_id, model)
                after_snap = _capture_resource_snapshot()
                with self._lock:
                    rec = self._tasks.get(task_id)
                    if rec is not None:
                        rec.cancel_hook = None
                        rec.status = "cancelled"
                        rec.finished_at = time.time()
                        if after_snap:
                            rec.vram_snapshot["after"] = after_snap
                        rec.error = {
                            "code": "task_cancelled",
                            "message": str(exc) or "任务已手动停止",
                            "details": None,
                        }
                        rec.append_event(
                            stage="已手动停止",
                            status="warn",
                            message=str(exc) or "任务已手动停止并释放 GPU 执行权",
                        )
            except GatewayError as exc:
                logger.warning("任务 %s (%s) 业务失败: %s", task_id, model, exc.message)
                after_snap = _capture_resource_snapshot()
                with self._lock:
                    rec = self._tasks.get(task_id)
                    if rec is not None:
                        rec.cancel_hook = None
                        rec.status = "failed"
                        rec.finished_at = time.time()
                        if after_snap:
                            rec.vram_snapshot["after"] = after_snap
                        rec.error = {
                            "code": exc.code,
                            "message": exc.message,
                            "details": exc.details,
                        }
                        rec.append_event(
                            stage="执行失败",
                            status="err",
                            message=f"[{exc.code}] {exc.message}",
                        )
            except Exception as exc:
                logger.exception("任务 %s (%s) 异常失败", task_id, model)
                after_snap = _capture_resource_snapshot()
                with self._lock:
                    rec = self._tasks.get(task_id)
                    if rec is not None:
                        rec.cancel_hook = None
                        rec.status = "failed"
                        rec.finished_at = time.time()
                        if after_snap:
                            rec.vram_snapshot["after"] = after_snap
                        rec.error = {
                            "code": "execution_error",
                            "message": str(exc) or "推理任务执行失败",
                            "details": {"type": exc.__class__.__name__},
                        }
                        rec.append_event(
                            stage="异常中断",
                            status="err",
                            message=f"[{exc.__class__.__name__}] {str(exc) or '推理任务执行失败'}",
                        )

        self._executor.submit(_runner)
        return record.to_dict(base_url=base_url)

    def record_sync(
        self,
        model: str,
        fn: Callable[[str], Dict[str, Any]],
        params_summary: Optional[Dict[str, Any]] = None,
        endpoint: Optional[str] = None,
        request_details: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """执行同步推理请求并全程审计写入任务队列，不改变同步接口返回值或异常行为。"""
        task_id = uuid.uuid4().hex[:12]
        now = time.time()
        clean_details = sanitize_request_details(request_details or params_summary or {})
        before_snap = _capture_resource_snapshot()
        record = TaskRecord(
            task_id=task_id,
            model=model,
            mode="sync",
            endpoint=endpoint,
            status="running",
            created_at=now,
            started_at=now,
            params_summary=params_summary or {},
            request_details=clean_details if isinstance(clean_details, dict) else {"payload": clean_details},
        )
        if before_snap:
            record.vram_snapshot["before"] = before_snap
        record.append_event(
            stage="同步请求",
            status="info",
            message=f"收到同步推理请求并立即开始执行（{endpoint or model}）",
        )
        with self._lock:
            self._tasks[task_id] = record
            self._prune_locked()

        try:
            result = fn(task_id)
            output_files = self._extract_output_files(result)
            after_snap = _capture_resource_snapshot()
            with self._lock:
                rec = self._tasks.get(task_id)
                if rec is not None:
                    rec.cancel_hook = None
                    rec.status = "succeeded"
                    rec.finished_at = time.time()
                    rec.result = result
                    rec.output_files = output_files
                    if after_snap:
                        rec.vram_snapshot["after"] = after_snap
                    run_sec = round(max(0.0, rec.finished_at - now), 2)
                    tail = f"产出 {len(output_files)} 个媒体文件" if output_files else "已返回结构化响应"
                    rec.append_event(
                        stage="执行完成",
                        status="ok",
                        message=f"同步执行成功（耗时 {run_sec}s，{tail}）",
                    )
            return result
        except TaskCancelledError as exc:
            after_snap = _capture_resource_snapshot()
            with self._lock:
                rec = self._tasks.get(task_id)
                if rec is not None:
                    rec.cancel_hook = None
                    rec.status = "cancelled"
                    rec.finished_at = time.time()
                    if after_snap:
                        rec.vram_snapshot["after"] = after_snap
                    rec.error = {"code": "task_cancelled", "message": str(exc) or "任务已手动停止", "details": None}
                    rec.append_event(stage="已手动停止", status="warn", message=str(exc) or "同步任务已手动停止")
            raise GatewayError("task_cancelled", str(exc) or "任务已手动停止", status_code=499) from exc
        except GatewayError as exc:
            after_snap = _capture_resource_snapshot()
            with self._lock:
                rec = self._tasks.get(task_id)
                if rec is not None:
                    rec.cancel_hook = None
                    rec.status = "failed"
                    rec.finished_at = time.time()
                    if after_snap:
                        rec.vram_snapshot["after"] = after_snap
                    rec.error = {
                        "code": exc.code,
                        "message": exc.message,
                        "details": exc.details,
                    }
                    rec.append_event(
                        stage="执行失败",
                        status="err",
                        message=f"[{exc.code}] {exc.message}",
                    )
            raise
        except Exception as exc:
            after_snap = _capture_resource_snapshot()
            with self._lock:
                rec = self._tasks.get(task_id)
                if rec is not None:
                    rec.cancel_hook = None
                    rec.status = "failed"
                    rec.finished_at = time.time()
                    if after_snap:
                        rec.vram_snapshot["after"] = after_snap
                    rec.error = {
                        "code": "execution_error",
                        "message": str(exc) or "同步推理执行失败",
                        "details": {"type": exc.__class__.__name__},
                    }
                    rec.append_event(
                        stage="异常中断",
                        status="err",
                        message=f"[{exc.__class__.__name__}] {str(exc) or '同步推理执行失败'}",
                    )
            raise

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
        limit: int = 50,
        base_url: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """按创建时间倒序列出任务。"""
        with self._lock:
            records = list(reversed(self._tasks.values()))
            items: List[Dict[str, Any]] = []
            for rec in records:
                if model and rec.model != model:
                    continue
                if status and rec.status != status:
                    continue
                items.append(rec.to_dict(base_url=base_url))
                if len(items) >= limit:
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
            files_to_remove = list(rec.output_files)
            self._tasks.pop(task_id, None)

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
        self._executor.shutdown(wait=False, cancel_futures=False)


task_manager = TaskManager(max_workers=1)

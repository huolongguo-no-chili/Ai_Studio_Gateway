"""统一异步任务队列与状态管理器。"""

from __future__ import annotations

import logging
import os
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


@dataclass
class TaskRecord:
    """单个异步任务的完整生命周期记录。"""

    task_id: str
    model: str
    status: str = "queued"  # queued | running | succeeded | failed
    created_at: float = field(default_factory=time.time)
    started_at: Optional[float] = None
    finished_at: Optional[float] = None
    params_summary: Dict[str, Any] = field(default_factory=dict)
    result: Optional[Dict[str, Any]] = None
    error: Optional[Dict[str, Any]] = None
    output_files: List[str] = field(default_factory=list)

    def to_dict(self, base_url: Optional[str] = None) -> Dict[str, Any]:
        elapsed_sec: Optional[float] = None
        if self.started_at is not None:
            end_ts = self.finished_at if self.finished_at is not None else time.time()
            elapsed_sec = round(max(0.0, end_ts - self.started_at), 2)
        data: Dict[str, Any] = {
            "task_id": self.task_id,
            "model": self.model,
            "status": self.status,
            "created_at": round(self.created_at, 3),
            "started_at": round(self.started_at, 3) if self.started_at else None,
            "finished_at": round(self.finished_at, 3) if self.finished_at else None,
            "elapsed_sec": elapsed_sec,
            "params_summary": self.params_summary,
            "result": self.result,
            "error": self.error,
        }
        if base_url:
            data["poll_url"] = f"{base_url.rstrip('/')}/api/v1/tasks/{self.task_id}"
        return data


class TaskManager:
    """
    基于单卡串行执行队列的异步任务管理器。
    使用工作线程池执行后台推理任务，避免并发抢占导致不必要的显存抖动。
    """

    def __init__(self, max_workers: int = 1) -> None:
        self._lock = threading.Lock()
        self._tasks: "OrderedDict[str, TaskRecord]" = OrderedDict()
        # 单卡 GPU 推理队列：按 FIFO 串行调度，显存零抖动
        self._executor = ThreadPoolExecutor(
            max_workers=max_workers, thread_name_prefix="gpu-worker"
        )

    def _prune_locked(self) -> None:
        """超出历史上限时淘汰最早结束的任务。"""
        limit = settings.max_tasks_history
        while len(self._tasks) > limit:
            evict_id = None
            for tid, rec in self._tasks.items():
                if rec.status in ("succeeded", "failed"):
                    evict_id = tid
                    break
            if evict_id is None:
                break
            self._tasks.pop(evict_id, None)

    def submit(
        self,
        model: str,
        fn: Callable[[str], Dict[str, Any]],
        params_summary: Optional[Dict[str, Any]] = None,
        base_url: Optional[str] = None,
    ) -> Dict[str, Any]:
        """提交异步任务并立即返回排队句柄。"""
        task_id = uuid.uuid4().hex[:12]
        record = TaskRecord(
            task_id=task_id,
            model=model,
            status="queued",
            params_summary=params_summary or {},
        )
        with self._lock:
            self._tasks[task_id] = record
            self._prune_locked()

        def _runner() -> None:
            with self._lock:
                rec = self._tasks.get(task_id)
                if rec is None:
                    return
                rec.status = "running"
                rec.started_at = time.time()
            try:
                result = fn(task_id)
                output_files = self._extract_output_files(result)
                with self._lock:
                    rec = self._tasks.get(task_id)
                    if rec is not None:
                        rec.status = "succeeded"
                        rec.finished_at = time.time()
                        rec.result = result
                        rec.output_files = output_files
            except GatewayError as exc:
                logger.warning("任务 %s (%s) 业务失败: %s", task_id, model, exc.message)
                with self._lock:
                    rec = self._tasks.get(task_id)
                    if rec is not None:
                        rec.status = "failed"
                        rec.finished_at = time.time()
                        rec.error = {
                            "code": exc.code,
                            "message": exc.message,
                            "details": exc.details,
                        }
            except Exception as exc:
                logger.exception("任务 %s (%s) 异常失败", task_id, model)
                with self._lock:
                    rec = self._tasks.get(task_id)
                    if rec is not None:
                        rec.status = "failed"
                        rec.finished_at = time.time()
                        rec.error = {
                            "code": "execution_error",
                            "message": str(exc) or "推理任务执行失败",
                            "details": {"type": exc.__class__.__name__},
                        }

        self._executor.submit(_runner)
        return record.to_dict(base_url=base_url)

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
        """获取单个任务详情。"""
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

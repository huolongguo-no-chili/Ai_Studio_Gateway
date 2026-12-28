"""统一任务队列与规范化数据库持久化管理器（全量持久化 6 模型同步/异步任务，零非结构化二进制入库）。"""

from __future__ import annotations

import atexit
import contextvars
import hashlib
import json
import logging
import os
from pathlib import Path
import shutil
import threading
import time
import uuid
from concurrent.futures import CancelledError, ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

from sqlalchemy import Engine
from sqlalchemy.exc import IntegrityError

from app.config import settings
from app.db.repository import (
    TaskRepository,
    output_filenames,
    _strip_expired_media_urls,
    sanitize_structured_payload,
    serialize_task_row,
)
from app.db.session import build_engine_and_session
from app.errors import GatewayError

logger = logging.getLogger("gateway.tasks")

request_resources = contextvars.ContextVar("gateway_request_resources", default=None)


def idempotency_key(request: Any) -> Optional[str]:
    return request.headers.get("Idempotency-Key") or request.headers.get("X-Idempotency-Key")


def register_upload(path: Union[str, Path]) -> None:
    bag = request_resources.get()
    if bag is not None:
        bag["uploads"].append(str(path))


def discard_paths(paths: Any) -> List[str]:
    remaining: List[str] = []
    for path in paths:
        try:
            Path(path).unlink(missing_ok=True)
        except OSError:
            logger.warning("任务文件暂时无法清理 %s", path, exc_info=True)
            remaining.append(str(path))
    return remaining


class TaskCancelledError(Exception):
    """用户手动停止任务时抛出的受控中断信号。"""


def sanitize_request_details(obj: Any) -> Any:
    """递归清洗请求参数，剥离一切二进制/Base64 载荷为元数据体积摘要。"""
    return sanitize_structured_payload(obj, strip_urls=False)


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
class ActiveTaskRuntime:
    """当前进程内排队或运行中任务的内存运行时句柄（终态且清理完毕后即释放内存，历史由数据库承载）。"""

    task_id: str
    model: str
    mode: str = "async"
    endpoint: str = ""
    status: str = "queued"
    phase: str = "queued"
    seq: int = 1
    created_at: float = field(default_factory=time.time)
    started_at: Optional[float] = None
    finished_at: Optional[float] = None
    request_details: Dict[str, Any] = field(default_factory=dict)
    uploads: List[str] = field(default_factory=list, repr=False)
    generations: Dict[str, int] = field(default_factory=dict)
    publishing: List[str] = field(default_factory=list)
    cleanup_pending: bool = False
    cancel_event: threading.Event = field(default_factory=threading.Event, repr=False)
    cancel_hook: Optional[Callable[[], None]] = field(default=None, repr=False)
    future: Any = field(default=None, repr=False)
    sync_waiters: int = 0
    result: Optional[Dict[str, Any]] = None
    error: Optional[Dict[str, Any]] = None
    error_status_code: int = 500


class TaskManager:
    """
    基于单卡串行执行队列与规范化关系型数据库（PostgreSQL 17 / 测试 SQLite）的统一任务管理器。
    - 6 模型全部推理任务（sync 与 async）统一持久化落库，不设 200 条淘汰上限；
    - 严禁将图片/音视频二进制流写入数据库，产物媒体仅在当前算力会话本地磁盘暂存供即时预览与下载；
    - 资源装卸操作（拉盘/内存/显存）不写入任务数据库。
    """

    def __init__(self, max_workers: int = 1) -> None:
        self._lock = threading.RLock()
        self._max_workers = max_workers
        self._closed = False
        self._boot_id: str = os.getenv("AI_STUDIO_BOOT_ID") or uuid.uuid4().hex
        self._synced_public_origin: Optional[str] = None
        self._engine: Optional[Engine] = None
        self._repo: Optional[TaskRepository] = None
        self._is_postgres: bool = False
        self._active: Dict[str, ActiveTaskRuntime] = {}
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="gpu-worker")

    @property
    def boot_id(self) -> str:
        return self._boot_id

    @property
    def is_postgres(self) -> bool:
        return self._is_postgres

    def _ensure_repo(self) -> TaskRepository:
        with self._lock:
            if self._repo is None:
                engine, factory, is_pg = build_engine_and_session(":memory:")
                self._engine = engine
                self._repo = TaskRepository(factory)
                self._is_postgres = is_pg
                self._repo.ensure_node_exists(self._boot_id)
            return self._repo

    def open_ledger(
        self, target: Union[str, Path], boot_id: Optional[str] = None, *,
        previous_boot_id: Optional[str] = None, node_info: Optional[Dict[str, Any]] = None,
    ) -> None:
        """打开账本并恢复有明确归属的中断任务。"""
        with self._lock:
            if self._closed:
                self._executor = ThreadPoolExecutor(
                    max_workers=self._max_workers, thread_name_prefix="gpu-worker"
                )
                self._closed = False
            if boot_id:
                self._boot_id = boot_id
            self._synced_public_origin = None
            self._active.clear()
            if self._engine is not None:
                try:
                    self._engine.dispose()
                except Exception:
                    pass
            engine, factory, is_pg = build_engine_and_session(target)
            self._engine = engine
            self._repo = TaskRepository(factory)
            self._is_postgres = is_pg

        if node_info is None:
            self._repo.ensure_node_exists(self._boot_id)
        else:
            self.register_current_node(boot_id=self._boot_id, **node_info)
        # 自动检测并幂等迁入旧版 SQLite 单表 JSON 历史记录（支持原地文件升级或切换至 PostgreSQL）
        legacy_candidates: List[Path] = []
        if isinstance(target, Path) or (isinstance(target, str) and "://" not in str(target)):
            legacy_candidates.append(Path(target).resolve())
        default_legacy = (settings.tmp_dir / "tasks.sqlite3").resolve()
        if default_legacy not in legacy_candidates:
            legacy_candidates.append(default_legacy)
        for cand in legacy_candidates:
            self._repo.migrate_legacy_sqlite(cand)

        self._repo.recover_interrupted_tasks(self._boot_id, previous_boot_id=previous_boot_id)
        self._sweep_local_staging()

    def register_current_node(
        self,
        *,
        boot_id: str,
        gpu_name: str,
        vram_total_gb: float,
        ram_total_gb: float,
        public_origin: Optional[str] = None,
        app_version: str = "5.0.0",
        git_commit: Optional[str] = None,
    ) -> None:
        """在网关启动时登记或刷新当前算力实例节点元数据。"""
        with self._lock:
            self._boot_id = boot_id
            self._synced_public_origin = public_origin or None
        repo = self._ensure_repo()
        repo.register_node(
            boot_id=boot_id,
            gpu_name=gpu_name,
            vram_total_gb=vram_total_gb,
            ram_total_gb=ram_total_gb,
            public_origin=public_origin,
            app_version=app_version,
            git_commit=git_commit,
        )

    def sync_public_origin(self, origin: Optional[str] = None) -> Optional[str]:
        """当 Colab 隧道在网关启动后才就绪时，按需将最新公网地址同步写入 gateway_nodes.public_origin。"""
        from app.auth import public_origin as resolve_public_origin

        resolved = (origin if origin is not None else resolve_public_origin()).strip().rstrip("/")
        if not resolved:
            return None
        with self._lock:
            if resolved == self._synced_public_origin or self._repo is None:
                return resolved
            boot_id = self._boot_id
            repo = self._repo
        try:
            repo.update_node_public_origin(boot_id, resolved)
            with self._lock:
                self._synced_public_origin = resolved
        except Exception:
            logger.warning("同步节点公网地址失败 (%s)", boot_id, exc_info=True)
        return resolved

    def _sweep_local_staging(self) -> None:
        """网关启动时清理上一次进程遗留的本地临时暂存目录与未完成发布的 .part 文件。"""
        tasks_tmp = settings.tmp_dir / "tasks"
        if tasks_tmp.is_dir():
            for child in tasks_tmp.iterdir():
                try:
                    if child.is_dir():
                        shutil.rmtree(child)
                    else:
                        child.unlink(missing_ok=True)
                except OSError:
                    logger.warning("启动清理遗留任务暂存失败 %s", child, exc_info=True)
        if settings.output_dir.is_dir():
            for part_file in settings.output_dir.glob(".*.part"):
                discard_paths([part_file])

    def output_dir(self, tid: str) -> Path:
        folder = settings.tmp_dir / "tasks" / tid
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def _cleanup_runtime(self, rt: ActiveTaskRuntime) -> None:
        rt.uploads = discard_paths(rt.uploads)
        folder = settings.tmp_dir / "tasks" / rt.task_id
        rt.cleanup_pending = bool(rt.uploads)
        try:
            shutil.rmtree(folder)
        except FileNotFoundError:
            pass
        except OSError:
            rt.cleanup_pending = True
            logger.warning("任务暂存目录待清理 %s", folder, exc_info=True)

    @staticmethod
    def _discard_unpublished(rt: ActiveTaskRuntime) -> None:
        remaining: List[str] = []
        for name in rt.publishing:
            if Path(name).name != name or rt.task_id not in name:
                continue
            paths = (
                settings.output_dir / name,
                settings.output_dir / ("." + rt.task_id + "-" + name + ".part"),
            )
            if discard_paths(paths):
                remaining.append(name)
        rt.publishing = remaining

    def _release_if_settled_locked(self, tid: str) -> None:
        rt = self._active.get(tid)
        if rt is None:
            return
        if (
            rt.status in ("succeeded", "failed", "cancelled")
            and rt.sync_waiters <= 0
            and not rt.publishing
            and not rt.cleanup_pending
        ):
            self._active.pop(tid, None)

    def _check_media_files_exist(self, media_files: List[str]) -> bool:
        if not media_files:
            return False
        for fname in media_files:
            safe_name = os.path.basename(fname)
            if not safe_name or safe_name != fname:
                return False
            if self.is_publishing(safe_name):
                return False
            path = settings.output_dir / safe_name
            if path.is_symlink() or not path.is_file():
                return False
        return True

    def _serialize(self, row: Any, *, include_timeline: bool, base_url: Optional[str]) -> Dict[str, Any]:
        with self._lock:
            rt = self._active.get(row.task_id)
            live_seq = rt.seq if rt is not None else None
        item = serialize_task_row(
            row,
            include_timeline=include_timeline,
            current_boot_id=self._boot_id,
            base_url=base_url,
            check_media_exists=self._check_media_files_exist,
            live_seq=live_seq,
        )
        if item["status"] == "running":
            from app.core.vram_manager import vram_manager

            item["progress"] = vram_manager.get_task_progress(row.task_id)
        return item

    def is_cancelled(self, task_id: Optional[str]) -> bool:
        """检查指定任务是否已收到用户停止信号。"""
        if not task_id:
            return False
        with self._lock:
            rt = self._active.get(task_id)
            if rt is not None:
                return bool(rt.cancel_event.is_set() or rt.status == "cancelled")
        repo = self._ensure_repo()
        row = repo.get_task(task_id, include_events=False)
        return bool(row is not None and row.status == "cancelled")

    def check_cancelled(self, task_id: Optional[str]) -> None:
        """若任务已被手动停止，立刻抛出 TaskCancelledError 中止执行。"""
        if self.is_cancelled(task_id):
            raise TaskCancelledError("任务已被用户手动停止")

    def set_cancel_hook(self, task_id: Optional[str], hook: Optional[Callable[[], None]]) -> None:
        """为正在执行的推理任务注册即时中断钩子（如 ComfyUI /interrupt）。"""
        if not task_id:
            return
        with self._lock:
            rt = self._active.get(task_id)
            if rt is None or rt.status != "running":
                return
            rt.cancel_hook = hook
            if hook and rt.cancel_event.is_set():
                rt.cancel_hook = None
            else:
                return
        hook()

    def cancel(self, task_id: str, base_url: Optional[str] = None) -> Dict[str, Any]:
        repo = self._ensure_repo()
        hook: Optional[Callable[[], None]] = None
        was_queued = False
        cancel_ts = time.time()
        seq_for_db: Optional[int] = None
        created_at = cancel_ts
        started_at: Optional[float] = None
        rt_to_clean: Optional[ActiveTaskRuntime] = None

        with self._lock:
            rt = self._active.get(task_id)
            if rt is not None:
                if rt.status not in ("queued", "running") or rt.cancel_event.is_set():
                    row = repo.get_task(task_id, include_events=True)
                    if row is None:
                        raise GatewayError("task_not_found", "任务不存在", status_code=404)
                    return self._serialize(row, include_timeline=True, base_url=base_url)
                rt.cancel_event.set()
                hook, rt.cancel_hook = rt.cancel_hook, None
                was_queued = rt.status == "queued"
                if was_queued:
                    if rt.future:
                        rt.future.cancel()
                    rt.status = rt.phase = "cancelled"
                    rt.finished_at = cancel_ts
                    rt.error = {"code": "task_cancelled", "message": "任务在排队阶段已取消"}
                    rt.error_status_code = 409
                    rt_to_clean = rt
                else:
                    rt.phase = "cancelling"
                rt.seq += 1
                seq_for_db = rt.seq
                created_at = rt.created_at
                started_at = rt.started_at

        if seq_for_db is None:
            row = repo.get_task(task_id, include_events=True)
            if row is None:
                raise GatewayError("task_not_found", "任务不存在", status_code=404)
            if row.status in ("queued", "running") and row.node_boot_id != self._boot_id:
                raise GatewayError("task_on_other_node", "任务在另一个网关运行，请从原网关发送停止请求", status_code=409)
            return self._serialize(row, include_timeline=True, base_url=base_url)

        repo.mark_cancel_requested(
            task_id=task_id,
            was_queued=was_queued,
            cancel_ts=cancel_ts,
            created_at=created_at,
            started_at=started_at,
            seq=seq_for_db,
        )

        if rt_to_clean is not None:
            self._cleanup_runtime(rt_to_clean)
            with self._lock:
                self._release_if_settled_locked(task_id)

        if hook:
            threading.Thread(target=hook, name="stop-" + task_id, daemon=True).start()

        row = repo.get_task(task_id, include_events=True)
        if row is None:
            raise GatewayError("task_not_found", "任务不存在", status_code=404)
        return self._serialize(row, include_timeline=True, base_url=base_url)

    def add_event(
        self,
        task_id: Optional[str],
        stage: str,
        message: str,
        status: str = "info",
    ) -> None:
        """线程安全地向指定任务追加关键阶段事件（禁止高频百分比 tick 刷库）。"""
        if not task_id:
            return
        repo = self._ensure_repo()
        now = time.time()
        with self._lock:
            rt = self._active.get(task_id)
            if rt is None:
                return
            rt.seq += 1
            seq = rt.seq
            elapsed = max(0.0, now - rt.created_at)
        try:
            repo.append_event(
                task_id=task_id,
                seq=seq,
                stage=stage,
                message=message,
                status=status,
                ts=now,
                elapsed_sec=elapsed,
            )
        except Exception:
            logger.warning("追加任务时间线事件失败 %s (%s)", task_id, stage, exc_info=True)

    def _admit(
        self,
        model: str,
        fn: Callable[[str], Dict[str, Any]],
        summary: Optional[Dict[str, Any]],
        endpoint: Optional[str],
        details: Optional[Dict[str, Any]],
        mode: str,
        explicit_uploads: Optional[List[str]] = None,
    ) -> Tuple[Optional[ActiveTaskRuntime], Any]:
        from app.core.vram_manager import vram_manager

        repo = self._ensure_repo()
        raw_details = details or {}
        clean_details = sanitize_request_details(raw_details)
        bag = request_resources.get() or {}
        key = bag.get("key")

        seen_paths: List[str] = []
        for p in list(explicit_uploads or []) + list(bag.get("uploads", [])):
            sp = str(p)
            if sp and sp not in seen_paths:
                seen_paths.append(sp)
        uploads = seen_paths

        fingerprint: Optional[str] = None
        if key:
            # 必须对未脱敏的原始请求载荷 + 全部上传文件字节计算 SHA-256，防止不同 Base64/签名 URL 脱敏后摘要碰撞串任务
            digest = hashlib.sha256(
                json.dumps([endpoint or "", raw_details], sort_keys=True, default=str).encode("utf-8")
            )
            for name in uploads:
                with open(name, "rb") as stream:
                    digest.update(hashlib.file_digest(stream, "sha256").digest())
            fingerprint = digest.hexdigest()

        def reuse(existing):
            if existing.request_fingerprint != fingerprint:
                raise GatewayError("idempotency_conflict", "相同幂等键的输入不同", status_code=409)
            with self._lock:
                active = self._active.get(existing.task_id)
                if active is not None and mode == "sync":
                    active.sync_waiters += 1
                return active, existing

        existing = repo.find_by_idempotency_key(key) if key else None
        if existing is not None:
            return reuse(existing)

        mids = vram_manager.require_ready(model, raw_details)
        with self._lock:
            tid = uuid.uuid4().hex
            now = time.time()
            rt = ActiveTaskRuntime(
                task_id=tid,
                model=model,
                mode=mode,
                endpoint=endpoint or "",
                status="queued",
                phase="queued",
                seq=1,
                created_at=now,
                request_details=clean_details if isinstance(clean_details, dict) else {},
                uploads=uploads,
                generations=vram_manager.generations(mids),
                sync_waiters=1 if mode == "sync" else 0,
            )
            try:
                existing = repo.create_task(
                    task_id=tid,
                    node_boot_id=self._boot_id,
                    model_id=model,
                    mode=mode,
                    endpoint=endpoint or "",
                    created_at=now,
                    params_summary=summary or {},
                    request_details=rt.request_details,
                    idempotency_key=key,
                    request_fingerprint=fingerprint,
                )
            except IntegrityError:
                existing = repo.find_by_idempotency_key(key) if key else None
                if existing is None:
                    raise
            if existing is not None:
                return reuse(existing)
            self._active[tid] = rt
            rt.future = self._executor.submit(self._run, rt, fn, mids)
            if "uploads" in bag:
                bag["uploads"].clear()

        row = repo.get_task(tid, include_events=True)
        return rt, row

    def submit(
        self,
        model: str,
        fn: Callable[[str], Dict[str, Any]],
        params_summary: Optional[Dict[str, Any]] = None,
        base_url: Optional[str] = None,
        endpoint: Optional[str] = None,
        request_details: Optional[Dict[str, Any]] = None,
        explicit_uploads: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        _, row = self._admit(
            model,
            fn,
            params_summary,
            endpoint,
            request_details,
            "async",
            explicit_uploads=explicit_uploads,
        )
        return self._serialize(row, include_timeline=True, base_url=base_url)

    def record_sync(
        self,
        model: str,
        fn: Callable[[str], Dict[str, Any]],
        params_summary: Optional[Dict[str, Any]] = None,
        endpoint: Optional[str] = None,
        request_details: Optional[Dict[str, Any]] = None,
        base_url: Optional[str] = None,
        explicit_uploads: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        rt, existing_row = self._admit(
            model,
            fn,
            params_summary,
            endpoint,
            request_details,
            "sync",
            explicit_uploads=explicit_uploads,
        )
        if rt is None and existing_row is not None:
            # 另一网关已接单，保持同步接口的等待语义，只读该条任务直到终态。
            repo = self._ensure_repo()
            while existing_row.status in ("queued", "running"):
                time.sleep(1)
                existing_row = repo.get_task(existing_row.task_id, include_events=False)
                if existing_row is None:
                    raise GatewayError("task_not_found", "该任务已被删除", status_code=404)
            # 幂等键命中已结束的历史任务：若属于旧会话临时媒体，严禁重新签发失效下载链接
            if existing_row.status == "succeeded":
                has_media = bool(existing_row.has_ephemeral_media or existing_row.media_files)
                same_node = bool(existing_row.node_boot_id) and existing_row.node_boot_id == self._boot_id
                if has_media and (not same_node or not self._check_media_files_exist(list(existing_row.media_files or []))):
                    return _strip_expired_media_urls(existing_row.result_payload)
                from app.auth import refresh_result_urls

                return refresh_result_urls(existing_row.result_payload, base_url)
            raise GatewayError(
                existing_row.error_code or "task_cancelled",
                existing_row.error_message or "任务已停止",
                status_code=409,
                details=existing_row.error_details,
            )

        assert rt is not None
        try:
            if rt.future:
                try:
                    rt.future.result()
                except CancelledError:
                    pass
            if rt.status == "succeeded":
                from app.auth import refresh_result_urls

                return refresh_result_urls(rt.result, base_url)
            err = rt.error or {}
            raise GatewayError(
                err.get("code", "task_cancelled"),
                err.get("message", "任务已停止"),
                status_code=rt.error_status_code or 409,
                details=err.get("details"),
            )
        finally:
            with self._lock:
                rt.sync_waiters = max(0, rt.sync_waiters - 1)
                self._release_if_settled_locked(rt.task_id)

    def _run(self, rt: ActiveTaskRuntime, fn: Callable[[str], Dict[str, Any]], mids: List[str]) -> None:
        from app.core.model_cache import disk_sync_manager
        from app.core.vram_manager import vram_manager

        repo = self._ensure_repo()
        prepared: List[Tuple[Path, Path]] = []

        def check() -> None:
            if rt.cancel_event.is_set():
                raise TaskCancelledError("任务已停止")

        try:
            with vram_manager.execution_slot(check), disk_sync_manager.hold(*mids):
                vram_manager.require_ready(rt.model, rt.request_details)
                before_snap = _capture_resource_snapshot()
                with self._lock:
                    check()
                    rt.started_at = time.time()
                    rt.status = rt.phase = "running"
                    rt.seq += 1
                    run_seq = rt.seq
                    started_at = rt.started_at
                repo.mark_running(
                    task_id=rt.task_id,
                    started_at=started_at,
                    created_at=rt.created_at,
                    seq=run_seq,
                    before_snapshot=before_snap,
                )
                if vram_manager.generations(mids) != rt.generations:
                    raise GatewayError(
                        "residency_changed", "排队期间模型实例已变化，请重新提交", status_code=409
                    )
                result = fn(rt.task_id)
                check()
                files = output_filenames(result)
                if files:
                    if any(Path(name).name != name or rt.task_id not in name for name in files):
                        raise ValueError("产物缺少任务归属")
                    settings.output_dir.mkdir(exist_ok=True, parents=True)
                    with self._lock:
                        rt.publishing = list(files)
                for name in files:
                    pending = settings.output_dir / ("." + rt.task_id + "-" + name + ".part")
                    prepared.append((pending, settings.output_dir / name))
                    shutil.copyfile(self.output_dir(rt.task_id) / name, pending)
                    check()
                after_snap = _capture_resource_snapshot()
                self._cleanup_runtime(rt)
                for pending, target in prepared:
                    check()
                    os.replace(pending, target)

                from app.auth import refresh_result_urls

                stored_result = refresh_result_urls(result, None, for_storage=True)
                with self._lock:
                    check()
                    rt.publishing = []
                    rt.result = stored_result
                    rt.finished_at = time.time()
                    rt.status = rt.phase = "succeeded"
                    rt.cancel_hook = None
                    rt.seq += 1
                    done_seq = rt.seq
                    fin_at = rt.finished_at
                    cleanup_warn = rt.cleanup_pending

                repo.mark_succeeded(
                    task_id=rt.task_id,
                    finished_at=fin_at,
                    created_at=rt.created_at,
                    started_at=rt.started_at,
                    result=stored_result if isinstance(stored_result, dict) else {"value": stored_result},
                    media_files=files,
                    after_snapshot=after_snap,
                    seq=done_seq,
                )
                if cleanup_warn:
                    with self._lock:
                        rt.seq += 1
                        warn_seq = rt.seq
                    repo.append_event(
                        task_id=rt.task_id,
                        seq=warn_seq,
                        stage="暂存清理",
                        message="仍有文件待清理",
                        status="warn",
                        ts=fin_at,
                        elapsed_sec=max(0.0, fin_at - rt.created_at),
                    )
                with self._lock:
                    self._release_if_settled_locked(rt.task_id)
        except Exception as exc:
            with self._lock:
                if rt.status == "cancelled":
                    return
            self._cleanup_runtime(rt)
            self._discard_unpublished(rt)
            from app.core.vram_manager import _is_oom_error

            oom = _is_oom_error(exc)
            details = vram_manager._holders() if oom else getattr(exc, "details", None)
            with self._lock:
                if rt.status == "cancelled":
                    return
                stopped = rt.cancel_event.is_set() or isinstance(exc, TaskCancelledError)
                rt.status = rt.phase = "cancelled" if stopped else "failed"
                rt.finished_at = time.time()
                rt.cancel_hook = None
                err_code = (
                    "task_cancelled"
                    if stopped
                    else "out_of_memory"
                    if oom
                    else getattr(exc, "code", "execution_error")
                )
                err_msg = "任务已停止" if stopped else str(getattr(exc, "message", exc))
                rt.error_status_code = 409 if stopped or oom else int(getattr(exc, "status_code", 500))
                rt.error = {
                    "code": err_code,
                    "message": err_msg,
                    "details": details,
                }
                rt.seq += 1
                err_seq = rt.seq
                fin_at = rt.finished_at

            repo.mark_failed_or_cancelled(
                task_id=rt.task_id,
                stopped=stopped,
                finished_at=fin_at,
                created_at=rt.created_at,
                started_at=rt.started_at,
                error_code=err_code,
                error_message=err_msg,
                error_details=details,
                seq=err_seq,
            )
            with self._lock:
                self._release_if_settled_locked(rt.task_id)

    def enqueue_resource(self, fn: Callable[[], Any], models: Any = ()) -> Any:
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

    def progress_tick(self, tid: Optional[str]) -> None:
        """内存态递增活跃序号（绝不写数据库，避免采样步高频刷库）。"""
        if not tid:
            return
        with self._lock:
            rt = self._active.get(tid)
            if rt is not None and rt.status == "running":
                rt.seq += 1

    def get_by_key(self, key: str, base_url: str) -> Optional[Dict[str, Any]]:
        row = self._ensure_repo().find_by_idempotency_key(key)
        return self._serialize(row, include_timeline=True, base_url=base_url) if row is not None else None

    def known_key(self, key: Optional[str]) -> bool:
        if not key:
            return False
        repo = self._ensure_repo()
        return repo.find_by_idempotency_key(key) is not None

    def is_publishing(self, name: str) -> bool:
        with self._lock:
            return any(name in rt.publishing for rt in self._active.values())

    def is_file_servable_in_current_session(self, filename: str) -> bool:
        """校验产物文件是否归属于当前在线算力会话（若归属旧会话则禁止跨会话下载残留文件）。"""
        import re

        m = re.search(r"([0-9a-f]{32})", filename)
        if not m:
            return True
        tid = m.group(1)
        repo = self._ensure_repo()
        row = repo.get_task(tid, include_events=False)
        if row is None:
            return True
        return bool(row.node_boot_id and row.node_boot_id == self._boot_id)

    def is_cleanup_pending(self, task_id: str) -> bool:
        with self._lock:
            rt = self._active.get(task_id)
            return bool(rt is not None and (rt.cleanup_pending or rt.publishing))

    def get(self, task_id: str, base_url: Optional[str] = None) -> Dict[str, Any]:
        """获取单个任务完整详情（含请求参数、时间线明细、显存快照与临时媒体可用态）。"""
        repo = self._ensure_repo()
        row = repo.get_task(task_id, include_events=True)
        if row is None:
            raise GatewayError(
                code="task_not_found",
                message=f"任务不存在: {task_id}",
                status_code=404,
            )
        return self._serialize(row, include_timeline=True, base_url=base_url)

    def query_tasks(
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
        base_url: Optional[str] = None,
    ) -> Tuple[List[Dict[str, Any]], int]:
        """按条件分页查询任务列表（不查时间线子表，返回 (items, total)）。"""
        repo = self._ensure_repo()
        rows, total = repo.list_tasks(
            model=model,
            status=status,
            mode=mode,
            active=active,
            page=page,
            page_size=page_size,
            cursor=cursor,
            limit=limit,
        )
        items = [self._serialize(row, include_timeline=False, base_url=base_url) for row in rows]
        return items, total

    def list_tasks(
        self,
        model: Optional[str] = None,
        status: Optional[str] = None,
        limit: Optional[int] = 50,
        base_url: Optional[str] = None,
        active: bool = False,
        cursor: Optional[Tuple[float, str]] = None,
        mode: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """兼容按游标或条数列出任务的快捷方法。"""
        items, _ = self.query_tasks(
            model=model,
            status=status,
            mode=mode,
            active=active,
            cursor=cursor,
            limit=limit,
            base_url=base_url,
        )
        return items

    def delete(self, task_id: str, delete_files: bool = False) -> Dict[str, Any]:
        """删除已完成/失败/已取消的任务记录（排队或运行中、或暂存隔离中的任务不可删除）。"""
        repo = self._ensure_repo()
        with self._lock:
            rt = self._active.get(task_id)
            if rt is not None:
                if rt.status in ("queued", "running"):
                    raise GatewayError(
                        code="task_active",
                        message="排队或运行中的任务不可删除",
                        status_code=409,
                    )
                if rt.publishing or rt.cleanup_pending:
                    raise GatewayError(
                        "cleanup_pending", "暂存文件仍在隔离，恢复清理后可删除记录", status_code=409
                    )

        row = repo.get_task(task_id, include_events=False)
        if row is None:
            raise GatewayError(
                code="task_not_found",
                message=f"任务不存在: {task_id}",
                status_code=404,
            )
        if row.status in ("queued", "running"):
            raise GatewayError(
                code="task_active",
                message="排队或运行中的任务不可删除",
                status_code=409,
            )

        files_to_remove = repo.delete_task(task_id) or []
        with self._lock:
            self._active.pop(task_id, None)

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
        repo = self._ensure_repo()
        return repo.queue_metrics()

    def shutdown(self) -> None:
        with self._lock:
            active_ids = [
                tid for tid, rt in self._active.items() if rt.status in ("queued", "running")
            ]
        for tid in active_ids:
            try:
                self.cancel(tid)
            except Exception:
                pass
        self._executor.shutdown(wait=True, cancel_futures=True)
        with self._lock:
            if self._repo is not None:
                try:
                    self._repo.mark_node_offline(self._boot_id)
                except Exception:
                    pass
            if self._engine is not None:
                try:
                    self._engine.dispose()
                except Exception:
                    pass
            self._engine = None
            self._repo = None
            self._synced_public_origin = None
            self._active.clear()
            self._closed = True


task_manager = TaskManager(max_workers=1)
atexit.register(lambda: task_manager._engine.dispose() if task_manager._engine is not None else None)

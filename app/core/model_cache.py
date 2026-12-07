"""云盘模型 → 本地高速 NVMe SSD 显式拉取管理器（多并发流式拷贝、实时进度条、可取消与断点续传）。"""

from __future__ import annotations

import logging
import os
import shutil
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from app.config import settings
from app.errors import GatewayError

logger = logging.getLogger("gateway.model_cache")

# 8 MB 顺序大块缓冲：显著压低 Google Drive FUSE RPC 次数，同时每 8MB 检查一次取消信号
_COPY_CHUNK_BYTES = 8 * 1024 * 1024
# 本地 SSD 预留安全余量（10 GB），防止拉满 /content 导致推理临时文件写入失败
_MIN_FREE_RESERVE_BYTES = 10 * 1024 * 1024 * 1024
# 多文件并发拉取线程数（对 70+ 分片的 FLUX.3 / Hy-MT3 提速明显）
_SYNC_WORKERS = 4
# 本地盘就绪扫描缓存 TTL（避免高频轮询反复 stat Drive FUSE）
_STATUS_CACHE_TTL = 15.0


class _SyncCancelledError(Exception):
    """用户主动取消磁盘拉取时抛出的内部信号。"""


def is_cache_enabled() -> bool:
    raw = os.environ.get("AI_STUDIO_LOCAL_CACHE", "1").strip().lower()
    return raw not in ("0", "false", "no", "off")


def is_remote_fuse_path(path: Path) -> bool:
    """判断路径是否位于 Google Drive FUSE 挂载点。"""
    s = str(path).replace("\\", "/")
    return s.startswith("/content/drive/") or s == "/content/drive"


def get_cache_root() -> Path:
    return Path(os.environ.get("AI_STUDIO_LOCAL_CACHE_DIR", "/content/model_cache"))


def _required_rel_paths_for(model_id: str) -> Optional[List[str]]:
    """
    返回需要同步的相对路径白名单（None 表示同步整个模型目录）：
    - minimax_h3 仅拉取固定 fl2va 5 件套，避免云盘目录里其他无关大模型占用磁盘；
    - bs_roformer 仅拉取固定 ckpt + yaml；
    - 其余 HuggingFace 目录模型同步整个目录。
    """
    if model_id == "minimax_h3":
        return list(settings.model_specs["minimax_h3"].required_files)
    if model_id == "bs_roformer":
        return [settings.bs_roformer_ckpt, settings.bs_roformer_yaml]
    return None


def _collect_source_entries(
    source_dir: Path, required_rel_paths: Optional[Iterable[str]] = None
) -> List[Tuple[Path, Path, int]]:
    """收集源目录内全部待核验的 (源文件, 相对路径, 字节大小) 列表。"""
    entries: List[Tuple[Path, Path, int]] = []
    if required_rel_paths is not None:
        for rel_str in required_rel_paths:
            rel = Path(rel_str)
            src = source_dir / rel
            try:
                if src.is_file():
                    entries.append((src, rel, src.stat().st_size))
            except OSError:
                continue
        return entries

    for root, _dirs, files in os.walk(source_dir):
        root_p = Path(root)
        for fname in sorted(files):
            if fname.startswith(".") or fname.endswith(".part"):
                continue
            src = root_p / fname
            try:
                if not src.is_file():
                    continue
                size = src.stat().st_size
            except OSError:
                continue
            entries.append((src, src.relative_to(source_dir), size))
    return entries


class ModelDiskSyncManager:
    """
    管理 6 个模型从云盘（Google Drive）到本地高速 SSD（/content/model_cache）的显式拉取：
    - 独立于 GPU/RAM 调度锁：拉取模型 A 期间模型 B 可照常推理；
    - 每个模型独立进度条（百分比、已拉 GB、总 GB、速率 MB/s、预计剩余秒数 ETA、已完成文件数）；
    - 支持随时取消（保留已拉完文件，下次点击自动断点续传）与手动清理本地磁盘缓存。
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._sync_states: Dict[str, Dict[str, Any]] = {}
        self._cancel_events: Dict[str, threading.Event] = {}
        self._local_status_cache: Dict[str, Tuple[float, Dict[str, Any]]] = {}

    def invalidate_cache(self, model_id: Optional[str] = None) -> None:
        with self._lock:
            if model_id is None:
                self._local_status_cache.clear()
            else:
                self._local_status_cache.pop(model_id, None)

    def needs_local_sync(self, model_id: str) -> bool:
        """判断该模型源目录是否在远程云盘 FUSE 上且启用了本地 SSD 缓存。"""
        spec = settings.model_specs[model_id]
        return is_cache_enabled() and is_remote_fuse_path(spec.directory)

    def get_sync_state(self, model_id: str) -> Dict[str, Any]:
        with self._lock:
            st = self._sync_states.get(model_id)
            if st is None:
                return {
                    "status": "idle",
                    "progress_pct": 0.0,
                    "copied_gb": 0.0,
                    "total_gb": 0.0,
                    "speed_mb_s": 0.0,
                    "eta_sec": None,
                    "done_files": 0,
                    "total_files": 0,
                    "current_file": None,
                    "message": None,
                    "error": None,
                }
            return dict(st)

    def get_all_sync_states(self) -> Dict[str, Dict[str, Any]]:
        out: Dict[str, Dict[str, Any]] = {}
        for mid in settings.model_specs:
            st = self.get_sync_state(mid)
            if st["status"] != "idle":
                out[mid] = st
        return out

    def check_local_disk_status(
        self, model_id: str, force: bool = False
    ) -> Dict[str, Any]:
        """
        核验指定模型是否已完整拉取到本地高速 SSD 磁盘：
        - 若不在云盘 FUSE 环境（例如本地开发机），与云盘目录校验一致；
        - 若在 Colab 云盘环境，严格比对本地缓存目录文件齐全且大小一致（带 15s 缓存）。
        """
        spec = settings.model_specs[model_id]
        drive_info = settings.check_model_disk_status(model_id, force=force)
        drive_ready = bool(drive_info["disk_ready"])

        if not self.needs_local_sync(model_id):
            return {
                "drive_ready": drive_ready,
                "local_disk_ready": drive_ready,
                "needs_sync": False,
                "local_dir": str(spec.directory),
                "local_cached_gb": 0.0,
                "total_size_gb": 0.0,
                "sync": self.get_sync_state(model_id),
            }

        now = time.monotonic()
        sync_st = self.get_sync_state(model_id)
        if not force and sync_st["status"] != "running":
            with self._lock:
                cached = self._local_status_cache.get(model_id)
                if cached is not None and (now - cached[0]) < _STATUS_CACHE_TTL:
                    res = dict(cached[1])
                    res["drive_ready"] = drive_ready
                    res["sync"] = sync_st
                    return res

        target_dir = get_cache_root() / model_id
        if not drive_ready:
            res = {
                "drive_ready": False,
                "local_disk_ready": False,
                "needs_sync": True,
                "local_dir": str(target_dir),
                "local_cached_gb": 0.0,
                "total_size_gb": 0.0,
                "sync": sync_st,
            }
            with self._lock:
                self._local_status_cache[model_id] = (now, dict(res))
            return res

        # 正在同步中直接视为未完全落盘（避免中途半截目录被误判就绪）
        if sync_st["status"] == "running":
            return {
                "drive_ready": True,
                "local_disk_ready": False,
                "needs_sync": True,
                "local_dir": str(target_dir),
                "local_cached_gb": float(sync_st.get("copied_gb") or 0.0),
                "total_size_gb": float(sync_st.get("total_gb") or 0.0),
                "sync": sync_st,
            }

        req_paths = _required_rel_paths_for(model_id)
        ready = False
        cached_bytes = 0
        total_bytes = 0
        try:
            entries = _collect_source_entries(spec.directory, required_rel_paths=req_paths)
            if entries:
                all_ok = True
                for _src, rel, size in entries:
                    total_bytes += size
                    dst = target_dir / rel
                    if dst.is_file():
                        try:
                            dst_size = dst.stat().st_size
                            if dst_size == size:
                                cached_bytes += dst_size
                                continue
                        except OSError:
                            pass
                    all_ok = False
                ready = all_ok
        except OSError as exc:
            logger.warning("校验模型 [%s] 本地 SSD 缓存失败: %s", model_id, exc)
            ready = False

        res = {
            "drive_ready": drive_ready,
            "local_disk_ready": ready,
            "needs_sync": True,
            "local_dir": str(target_dir),
            "local_cached_gb": round(cached_bytes / (1024**3), 2),
            "total_size_gb": round(total_bytes / (1024**3), 2),
            "sync": sync_st,
        }
        with self._lock:
            self._local_status_cache[model_id] = (now, dict(res))
        return res

    def resolve_local_model_dir(self, model_id: str) -> Path:
        """
        严格获取模型高速加载路径：
        - Colab 环境下必须先手动拉取到本地高速 SSD 磁盘，未拉取直接抛 409，绝不偷读慢速 Drive FUSE；
        - 非云盘环境直接返回模型源目录。
        """
        spec = settings.model_specs[model_id]
        if not self.needs_local_sync(model_id):
            return spec.directory

        st = self.check_local_disk_status(model_id, force=True)
        if not st["drive_ready"]:
            raise GatewayError(
                code="model_not_ready",
                message=f"{spec.name} 云盘权重未就绪，请检查 Google Drive 模型目录",
                status_code=503,
            )
        if not st["local_disk_ready"]:
            raise GatewayError(
                code="local_disk_not_ready",
                message=f"{spec.name} 尚未拉取到本地高速磁盘，请先点击「拉取到磁盘」等待完成后再入驻内存",
                status_code=409,
                details={
                    "model": model_id,
                    "local_cached_gb": st["local_cached_gb"],
                    "total_size_gb": st["total_size_gb"],
                },
            )
        return Path(st["local_dir"])

    def start_sync(self, model_id: str) -> Dict[str, Any]:
        """启动后台多并发流式拉取：将指定模型从云盘拉取到本地高速 SSD。"""
        if model_id not in settings.model_specs:
            raise GatewayError("invalid_model", f"未知模型标识: {model_id}", status_code=400)
        spec = settings.model_specs[model_id]
        drive_info = settings.check_model_disk_status(model_id, force=True)
        if not drive_info["disk_ready"]:
            raise GatewayError(
                code="model_not_ready",
                message=f"{spec.name} 云盘权重缺失，无法拉取到本地磁盘",
                status_code=503,
                details=drive_info,
            )

        if not self.needs_local_sync(model_id):
            st = {
                "status": "succeeded",
                "progress_pct": 100.0,
                "copied_gb": 0.0,
                "total_gb": 0.0,
                "speed_mb_s": 0.0,
                "eta_sec": 0.0,
                "done_files": 0,
                "total_files": 0,
                "current_file": None,
                "message": "当前为本地盘环境，无需拉取",
                "error": None,
            }
            with self._lock:
                self._sync_states[model_id] = st
            return {"accepted": True, "model": model_id, "sync": dict(st)}

        with self._lock:
            cur = self._sync_states.get(model_id)
            if cur and cur.get("status") == "running":
                raise GatewayError(
                    code="disk_sync_running",
                    message=f"{spec.name} 正在拉取到本地磁盘（{cur.get('progress_pct', 0):.0f}%），请等待完成或先取消",
                    status_code=409,
                    details=dict(cur),
                )
            cancel_ev = threading.Event()
            self._cancel_events[model_id] = cancel_ev
            init_state: Dict[str, Any] = {
                "status": "running",
                "progress_pct": 0.0,
                "copied_gb": 0.0,
                "total_gb": 0.0,
                "speed_mb_s": 0.0,
                "eta_sec": None,
                "done_files": 0,
                "total_files": 0,
                "current_file": None,
                "message": "正在扫描云盘文件清单...",
                "error": None,
            }
            self._sync_states[model_id] = init_state
            self._local_status_cache.pop(model_id, None)

        def _worker() -> None:
            cache_root = get_cache_root()
            target_dir = cache_root / model_id
            try:
                cache_root.mkdir(parents=True, exist_ok=True)
                target_dir.mkdir(parents=True, exist_ok=True)

                req_paths = _required_rel_paths_for(model_id)
                entries = _collect_source_entries(spec.directory, required_rel_paths=req_paths)
                if not entries:
                    raise GatewayError("disk_sync_empty", f"云盘目录 {spec.directory} 内无可拉取文件", status_code=500)

                total_bytes = sum(e[2] for e in entries)
                total_files = len(entries)
                pending: List[Tuple[Path, Path, int]] = []
                cached_bytes = 0
                done_files = 0

                for src, rel, size in entries:
                    dst = target_dir / rel
                    if dst.is_file():
                        try:
                            if dst.stat().st_size == size:
                                cached_bytes += size
                                done_files += 1
                                continue
                        except OSError:
                            pass
                    pending.append((src, rel, size))

                if not pending:
                    with self._lock:
                        self._sync_states[model_id] = {
                            "status": "succeeded",
                            "progress_pct": 100.0,
                            "copied_gb": round(total_bytes / (1024**3), 2),
                            "total_gb": round(total_bytes / (1024**3), 2),
                            "speed_mb_s": 0.0,
                            "eta_sec": 0.0,
                            "done_files": total_files,
                            "total_files": total_files,
                            "current_file": None,
                            "message": f"本地磁盘已完整就绪 ({total_bytes / (1024**3):.2f} GB)",
                            "error": None,
                        }
                        self._local_status_cache.pop(model_id, None)
                    return

                need_bytes = sum(e[2] for e in pending)
                free_bytes = shutil.disk_usage(cache_root).free
                if free_bytes < need_bytes + _MIN_FREE_RESERVE_BYTES:
                    raise GatewayError(
                        code="disk_space_insufficient",
                        message=(
                            f"本地磁盘剩余空间不足：拉取 {spec.name} 需 {need_bytes / (1024**3):.1f} GB"
                            f"（含 10 GB 安全余量），当前本地盘仅余 {free_bytes / (1024**3):.1f} GB，"
                            "请先手动清理其他模型的本地磁盘缓存后再试"
                        ),
                        status_code=507,
                    )

                # 大文件优先排在前面，避免最后单一大文件拖慢多并发尾部耗时
                pending.sort(key=lambda item: item[2], reverse=True)

                progress_lock = threading.Lock()
                copied_run = 0
                completed_files = done_files
                completed_bytes_committed = cached_bytes
                t_start = time.monotonic()
                last_emit = 0.0
                active_file = pending[0][1].name
                # 滑动窗口记录最近 ~4s 的瞬时吞吐，真实反映云盘限速或停顿（而非虚假的历史均值）
                speed_samples: deque[Tuple[float, int]] = deque([(t_start, 0)])

                def _update_progress(force_emit: bool = False) -> None:
                    nonlocal last_emit
                    now = time.monotonic()
                    if not force_emit and (now - last_emit) < 0.35:
                        return
                    last_emit = now
                    speed_samples.append((now, copied_run))
                    while len(speed_samples) > 2 and (now - speed_samples[0][0]) > 4.0:
                        speed_samples.popleft()
                    win_dt = max(0.05, now - speed_samples[0][0])
                    win_bytes = max(0, copied_run - speed_samples[0][1])
                    speed_bps = win_bytes / win_dt
                    done_total = min(total_bytes, cached_bytes + copied_run)
                    pct = round((done_total * 100.0) / max(1, total_bytes), 1)
                    speed_mbs = round(speed_bps / (1024 * 1024), 1)
                    remain = max(0, total_bytes - done_total)
                    eta_sec = round(remain / speed_bps, 1) if speed_bps > 1024 else None
                    done_gb = round(done_total / (1024**3), 2)
                    tot_gb = round(total_bytes / (1024**3), 2)
                    msg = (
                        f"拉取到磁盘 {pct:.0f}% ({done_gb:.1f}/{tot_gb:.1f} GB · {speed_mbs:.0f} MB/s)"
                        if speed_mbs >= 1.0
                        else f"拉取到磁盘 {pct:.0f}% ({done_gb:.1f}/{tot_gb:.1f} GB)"
                    )
                    with self._lock:
                        self._sync_states[model_id] = {
                            "status": "running",
                            "progress_pct": pct,
                            "copied_gb": done_gb,
                            "total_gb": tot_gb,
                            "speed_mb_s": speed_mbs,
                            "eta_sec": eta_sec,
                            "done_files": completed_files,
                            "total_files": total_files,
                            "current_file": active_file,
                            "message": msg,
                            "error": None,
                        }

                _update_progress(force_emit=True)

                def _copy_one(entry: Tuple[Path, Path, int]) -> None:
                    nonlocal copied_run, completed_files, completed_bytes_committed, active_file
                    src, rel, fsize = entry
                    if cancel_ev.is_set():
                        raise _SyncCancelledError()
                    dst = target_dir / rel
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    part_path = dst.with_name(f".{dst.name}.part")
                    with progress_lock:
                        active_file = rel.name
                    try:
                        with open(src, "rb") as fin, open(part_path, "wb") as fout:
                            while True:
                                if cancel_ev.is_set():
                                    raise _SyncCancelledError()
                                buf = fin.read(_COPY_CHUNK_BYTES)
                                if not buf:
                                    break
                                fout.write(buf)
                                with progress_lock:
                                    copied_run += len(buf)
                                    _update_progress(force_emit=False)
                        if cancel_ev.is_set():
                            raise _SyncCancelledError()
                        os.replace(part_path, dst)
                        with progress_lock:
                            completed_files += 1
                            completed_bytes_committed += fsize
                            _update_progress(force_emit=True)
                    except Exception:
                        try:
                            if part_path.exists():
                                part_path.unlink()
                        except OSError:
                            pass
                        raise

                workers = min(_SYNC_WORKERS, max(1, len(pending)))
                with ThreadPoolExecutor(max_workers=workers, thread_name_prefix=f"sync-{model_id}") as pool:
                    futures = [pool.submit(_copy_one, item) for item in pending]
                    try:
                        for fut in as_completed(futures):
                            fut.result()
                    except Exception:
                        # 任一分片异常或取消时立即广播中止信号，避免 pool.__exit__ 苦等其余线程拷完大文件
                        cancel_ev.set()
                        raise

                elapsed_total = max(0.05, time.monotonic() - t_start)
                avg_mbs = round((copied_run / (1024 * 1024)) / elapsed_total, 1)
                tot_gb = round(total_bytes / (1024**3), 2)
                logger.info(
                    "模型 [%s] 拉取到本地 SSD 完成：%.2f GB 耗时 %.1fs (均速 %.1f MB/s)",
                    model_id,
                    copied_run / (1024**3),
                    elapsed_total,
                    avg_mbs,
                )
                with self._lock:
                    self._sync_states[model_id] = {
                        "status": "succeeded",
                        "progress_pct": 100.0,
                        "copied_gb": tot_gb,
                        "total_gb": tot_gb,
                        "speed_mb_s": avg_mbs,
                        "eta_sec": 0.0,
                        "done_files": total_files,
                        "total_files": total_files,
                        "current_file": None,
                        "message": f"已拉取到本地磁盘 ({tot_gb:.2f} GB · {elapsed_total:.1f}s)",
                        "error": None,
                    }
                    self._local_status_cache.pop(model_id, None)
            except _SyncCancelledError:
                logger.info("模型 [%s] 拉取到本地磁盘已由用户取消（已落盘文件已保留支持续传）", model_id)
                committed_gb = round(completed_bytes_committed / (1024**3), 2) if "completed_bytes_committed" in locals() else 0.0
                tot_b = total_bytes if "total_bytes" in locals() else 0
                committed_pct = round((completed_bytes_committed * 100.0) / max(1, tot_b), 1) if tot_b > 0 and "completed_bytes_committed" in locals() else 0.0
                with self._lock:
                    prev = self._sync_states.get(model_id, {})
                    self._sync_states[model_id] = {
                        "status": "cancelled",
                        "progress_pct": committed_pct,
                        "copied_gb": committed_gb,
                        "total_gb": float(prev.get("total_gb") or 0.0),
                        "speed_mb_s": 0.0,
                        "eta_sec": None,
                        "done_files": int(prev.get("done_files") or 0),
                        "total_files": int(prev.get("total_files") or 0),
                        "current_file": None,
                        "message": "已取消拉取（已落盘文件已保留，下次点击可断点续传）",
                        "error": None,
                    }
                    self._local_status_cache.pop(model_id, None)
            except Exception as exc:
                err_msg = exc.message if isinstance(exc, GatewayError) else str(exc)
                logger.exception("模型 [%s] 拉取到本地磁盘失败: %s", model_id, err_msg)
                with self._lock:
                    prev = self._sync_states.get(model_id, {})
                    self._sync_states[model_id] = {
                        "status": "failed",
                        "progress_pct": float(prev.get("progress_pct") or 0.0),
                        "copied_gb": float(prev.get("copied_gb") or 0.0),
                        "total_gb": float(prev.get("total_gb") or 0.0),
                        "speed_mb_s": 0.0,
                        "eta_sec": None,
                        "done_files": int(prev.get("done_files") or 0),
                        "total_files": int(prev.get("total_files") or 0),
                        "current_file": None,
                        "message": "拉取到磁盘失败",
                        "error": err_msg[:500],
                    }
                    self._local_status_cache.pop(model_id, None)

        threading.Thread(target=_worker, daemon=True, name=f"disk-sync-{model_id}").start()
        return {"accepted": True, "model": model_id, "sync": self.get_sync_state(model_id)}

    def cancel_sync(self, model_id: str) -> Dict[str, Any]:
        """取消正在进行的本地磁盘拉取（已写完的文件保留供断点续传）。"""
        if model_id not in settings.model_specs:
            raise GatewayError("invalid_model", f"未知模型标识: {model_id}", status_code=400)
        with self._lock:
            ev = self._cancel_events.get(model_id)
            st = self._sync_states.get(model_id)
            if ev is None or not st or st.get("status") != "running":
                return {"cancelled": False, "model": model_id, "sync": self.get_sync_state(model_id)}
            ev.set()
            st["message"] = "正在取消拉取..."
        return {"cancelled": True, "model": model_id, "sync": self.get_sync_state(model_id)}

    def clear_local_cache(self, model_id: Optional[str] = None) -> Dict[str, Any]:
        """手动清理指定模型或全部模型的本地高速 SSD 缓存目录（绝不触碰 Google Drive 源文件）。"""
        targets = [model_id] if model_id else list(settings.model_specs.keys())
        for mid in targets:
            if mid not in settings.model_specs:
                raise GatewayError("invalid_model", f"未知模型标识: {mid}", status_code=400)
            st = self.get_sync_state(mid)
            if st["status"] == "running":
                raise GatewayError(
                    code="disk_sync_running",
                    message=f"{settings.model_specs[mid].name} 正在拉取到磁盘，请先取消后再清理",
                    status_code=409,
                )

        cache_root = get_cache_root()
        removed: List[str] = []
        freed_bytes = 0
        for mid in targets:
            target_dir = cache_root / mid
            if target_dir.exists():
                for root, _dirs, files in os.walk(target_dir):
                    for fn in files:
                        try:
                            freed_bytes += (Path(root) / fn).stat().st_size
                        except OSError:
                            pass
                shutil.rmtree(target_dir, ignore_errors=True)
                removed.append(mid)
            with self._lock:
                self._sync_states.pop(mid, None)
                self._local_status_cache.pop(mid, None)

        return {
            "cleared_models": removed,
            "freed_gb": round(freed_bytes / (1024**3), 2),
        }


disk_sync_manager = ModelDiskSyncManager()

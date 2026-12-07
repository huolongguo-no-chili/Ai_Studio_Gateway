"""云盘模型至本地高速 SSD 透明增量缓存层（绝不修改 Google Drive 落盘契约）。"""

from __future__ import annotations

import logging
import os
import shutil
import threading
import time
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Tuple

logger = logging.getLogger("gateway.model_cache")

# 8 MB 顺序大块缓冲：最大化 Google Drive FUSE 顺序吞吐，同时避免 Python 层细碎 RPC 与 GIL 争抢
_COPY_CHUNK_BYTES = 8 * 1024 * 1024
# 本地缓存前至少预留的本地盘安全余量（字节），防止写满 /content 导致推理临时文件失败
_MIN_FREE_RESERVE_BYTES = 15 * 1024 * 1024 * 1024

_MODEL_LOCKS_GUARD = threading.Lock()
_MODEL_LOCKS: Dict[str, threading.Lock] = {}


def _get_model_lock(model_id: str) -> threading.Lock:
    with _MODEL_LOCKS_GUARD:
        lock = _MODEL_LOCKS.get(model_id)
        if lock is None:
            lock = threading.Lock()
            _MODEL_LOCKS[model_id] = lock
        return lock


def _is_cache_enabled() -> bool:
    raw = os.environ.get("AI_STUDIO_LOCAL_CACHE", "1").strip().lower()
    return raw not in ("0", "false", "no", "off")


def _is_remote_fuse_path(path: Path) -> bool:
    """判断路径是否位于 Google Drive FUSE 挂载点（仅对慢速网络盘启用本地 SSD 预缓存）。"""
    s = str(path).replace("\\", "/")
    return s.startswith("/content/drive/") or s == "/content/drive"


def _get_cache_root() -> Path:
    return Path(os.environ.get("AI_STUDIO_LOCAL_CACHE_DIR", "/content/model_cache"))


def _collect_files(
    source_dir: Path, required_rel_paths: Optional[Iterable[str]] = None
) -> List[Tuple[Path, Path, int]]:
    """收集需同步的 (源文件, 相对路径, 文件字节数) 清单。"""
    entries: List[Tuple[Path, Path, int]] = []
    if required_rel_paths is not None:
        for rel_str in required_rel_paths:
            rel = Path(rel_str)
            src = source_dir / rel
            if src.is_file():
                entries.append((src, rel, src.stat().st_size))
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
            rel = src.relative_to(source_dir)
            entries.append((src, rel, size))
    return entries


def _copy_file_streaming(
    src: Path,
    dst: Path,
    on_chunk: Optional[Callable[[int], None]] = None,
) -> None:
    """使用 8MB 大块顺序拷贝并原子重命名，杜绝中断留下损坏半截文件。"""
    dst.parent.mkdir(parents=True, exist_ok=True)
    part_path = dst.with_name(f".{dst.name}.part")
    try:
        with open(src, "rb") as fin, open(part_path, "wb") as fout:
            while True:
                buf = fin.read(_COPY_CHUNK_BYTES)
                if not buf:
                    break
                fout.write(buf)
                if on_chunk is not None:
                    on_chunk(len(buf))
        os.replace(part_path, dst)
    except Exception:
        try:
            if part_path.exists():
                part_path.unlink()
        except OSError:
            pass
        raise


def ensure_local_model_dir(
    model_id: str,
    source_dir: Path,
    required_rel_paths: Optional[Iterable[str]] = None,
    progress_cb: Optional[Callable[[str], None]] = None,
) -> Path:
    """
    确保 Google Drive 上的模型权重已缓存至 Colab 本地高速 NVMe SSD，并返回实际加载目录：
    - 源目录不在 /content/drive 或关闭缓存时，直接返回 source_dir；
    - 本地缓存已完整命中（所有文件字节数一致）时，零拷贝秒返；
    - 本地盘空闲空间不足（< 待拷贝体积 + 15GB 安全余量）时，自动平滑回退直读 source_dir；
    - 拷贝期间每 0.5s 通过 progress_cb 上报进度百分比、已传 GB 与实时吞吐速度。
    """
    if not _is_cache_enabled() or not _is_remote_fuse_path(source_dir):
        return source_dir
    if not source_dir.exists():
        return source_dir

    cache_root = _get_cache_root()
    try:
        cache_root.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        logger.warning("创建本地模型缓存目录失败 (%s)，回退直读云盘: %s", cache_root, exc)
        return source_dir

    lock = _get_model_lock(model_id)
    with lock:
        target_dir = cache_root / model_id
        target_dir.mkdir(parents=True, exist_ok=True)

        try:
            entries = _collect_files(source_dir, required_rel_paths=required_rel_paths)
        except OSError as exc:
            logger.warning("扫描模型目录 %s 失败，回退直读云盘: %s", source_dir, exc)
            return source_dir

        if not entries:
            return source_dir

        pending: List[Tuple[Path, Path, int]] = []
        total_bytes = 0
        cached_bytes = 0
        for src, rel, size in entries:
            total_bytes += size
            dst = target_dir / rel
            if dst.is_file():
                try:
                    if dst.stat().st_size == size:
                        cached_bytes += size
                        continue
                except OSError:
                    pass
            pending.append((src, rel, size))

        if not pending:
            logger.info(
                "本地 SSD 缓存命中 [%s] (%d 文件, %.2f GB)，跳过 Drive FUSE 读取",
                model_id,
                len(entries),
                total_bytes / (1024**3),
            )
            return target_dir

        need_bytes = sum(item[2] for item in pending)
        try:
            free_bytes = shutil.disk_usage(cache_root).free
        except OSError:
            free_bytes = 0

        if free_bytes < need_bytes + _MIN_FREE_RESERVE_BYTES:
            logger.warning(
                "本地盘空间不足以缓存 %s（需要 %.2f GB + 15 GB 余量，当前可用 %.2f GB），自动回退直读云盘",
                model_id,
                need_bytes / (1024**3),
                free_bytes / (1024**3),
            )
            return source_dir

        logger.info(
            "开始将模型 [%s] 顺序缓存至本地 SSD：%d/%d 个文件（需拷贝 %.2f GB / 共 %.2f GB）",
            model_id,
            len(pending),
            len(entries),
            need_bytes / (1024**3),
            total_bytes / (1024**3),
        )

        copied_in_run = 0
        t_start = time.monotonic()
        last_report = 0.0

        def _emit(force: bool = False) -> None:
            nonlocal last_report
            if progress_cb is None:
                return
            now = time.monotonic()
            if not force and (now - last_report) < 0.5:
                return
            last_report = now
            done_total = cached_bytes + copied_in_run
            pct = min(100, int(done_total * 100 / max(1, total_bytes)))
            elapsed = max(0.05, now - t_start)
            speed_mbs = (copied_in_run / (1024 * 1024)) / elapsed
            done_gb = done_total / (1024**3)
            tot_gb = total_bytes / (1024**3)
            if speed_mbs >= 1.0:
                progress_cb(
                    f"缓存至本地 SSD {pct}% ({done_gb:.1f}/{tot_gb:.1f} GB · {speed_mbs:.0f} MB/s)"
                )
            else:
                progress_cb(f"缓存至本地 SSD {pct}% ({done_gb:.1f}/{tot_gb:.1f} GB)")

        _emit(force=True)
        try:
            for src, rel, _size in pending:
                dst = target_dir / rel

                def _on_chunk(n: int) -> None:
                    nonlocal copied_in_run
                    copied_in_run += n
                    _emit(force=False)

                _copy_file_streaming(src, dst, on_chunk=_on_chunk)
            _emit(force=True)
        except Exception as exc:
            logger.warning("模型 [%s] 缓存至本地 SSD 异常，回退直读云盘: %s", model_id, exc)
            return source_dir

        elapsed_total = max(0.01, time.monotonic() - t_start)
        avg_mbs = (copied_in_run / (1024 * 1024)) / elapsed_total
        logger.info(
            "模型 [%s] 本地 SSD 缓存完成：拷贝 %.2f GB 耗时 %.1fs (均速 %.1f MB/s) -> %s",
            model_id,
            copied_in_run / (1024**3),
            elapsed_total,
            avg_mbs,
            target_dir,
        )
        return target_dir

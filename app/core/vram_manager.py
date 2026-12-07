"""线程安全/异步安全的纯手动四级资源调度器（云盘 → 本地磁盘 → 系统内存 RAM → GPU 显存 VRAM）。

核心铁律：
1. 严格逐级流转：未拉取到本地 SSD 磁盘不可入驻内存；未入驻内存不可加载至显存；
2. 内存（RAM）与显存（VRAM）均支持多模型共存，绝不自动卸载内存，也绝不自动卸载显存；
3. 显存卸载默认「退回内存」保留 RAM 权重，仅在手动「卸载内存」时销毁并归还 OS；
4. 推理前严格校验目标模型已驻留显存，未就绪或空间不足时返回明确 409 引导用户手动操作。
"""

from __future__ import annotations

import ctypes
import gc
import logging
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import threading
import time
import uuid
from contextlib import contextmanager
from typing import Any, Callable, Dict, List, Optional

from app.config import settings
from app.core.resource_evidence import gpu_processes, workload_key, sample_usage
from app.core.model_cache import disk_sync_manager
from app.errors import GatewayError

logger = logging.getLogger("gateway.vram")


def _try_import_torch() -> Any:
    """延迟导入 PyTorch，避免纯 CPU/无 torch 开发环境导入失败。"""
    try:
        import torch  # type: ignore

        return torch
    except ImportError:
        return None


def free_ram_memory() -> None:
    """回收 Python 对象并通知 Linux glibc 立即将空闲堆内存归还操作系统。"""
    gc.collect()
    if platform.system() == "Linux":
        try:
            libc = ctypes.CDLL("libc.so.6")
            libc.malloc_trim(0)
        except Exception:
            pass


def free_cuda_memory() -> None:
    """回收 Python 对象并清空 PyTorch CUDA 显存缓存。"""
    gc.collect()
    torch = _try_import_torch()
    if torch is not None and torch.cuda.is_available():
        try:
            torch.cuda.synchronize()
        except Exception:
            pass
        torch.cuda.empty_cache()
        if hasattr(torch.cuda, "ipc_collect"):
            torch.cuda.ipc_collect()


def _is_oom_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return (
        exc.__class__.__name__ in ("OutOfMemoryError", "MemoryError")
        or "out of memory" in msg
        or "cuda oom" in msg
    )


def _read_nvidia_smi_stats() -> Optional[Dict[str, Any]]:
    """通过 nvidia-smi 直接读取物理 GPU 型号、显存与实时算力利用率（零 CUDA Context 额外开销）。"""
    smi = shutil.which("nvidia-smi")
    if not smi:
        return None
    try:
        out = subprocess.check_output(
            [
                smi,
                "--query-gpu=name,memory.used,memory.free,memory.total,utilization.gpu",
                "--format=csv,noheader,nounits",
            ],
            text=True,
            timeout=2,
            stderr=subprocess.DEVNULL,
        ).strip()
        if not out:
            return None
        first_line = out.splitlines()[0]
        parts = [p.strip() for p in first_line.split(",")]
        if len(parts) < 5:
            return None
        name = parts[0] or "NVIDIA GPU"
        used_mib = float(parts[1])
        free_mib = float(parts[2])
        total_mib = float(parts[3])
        gpu_util = float(parts[4]) if parts[4].replace(".", "", 1).isdigit() else 0.0
        if total_mib <= 0:
            return None
        used_gb = round(used_mib / 1024.0, 2)
        free_gb = round(free_mib / 1024.0, 2)
        total_gb = round(total_mib / 1024.0, 2)
        vram_pct = round((used_mib / total_mib) * 100.0, 1)
        return {
            "cuda_available": True,
            "gpu_name": name,
            "vram_used_gb": used_gb,
            "vram_free_gb": free_gb,
            "vram_total_gb": total_gb,
            "vram_utilization_pct": vram_pct,
            "gpu_utilization_pct": round(gpu_util, 1),
        }
    except Exception:
        return None


def _read_linux_meminfo() -> Optional[Dict[str, float]]:
    if not os.path.exists("/proc/meminfo"):
        return None
    try:
        info: Dict[str, int] = {}
        with open("/proc/meminfo", "r", encoding="utf-8") as fh:
            for line in fh:
                parts = line.split()
                if len(parts) >= 2:
                    key = parts[0].rstrip(":")
                    info[key] = int(parts[1]) * 1024
        total_b = info.get("MemTotal", 0)
        if total_b <= 0:
            return None
        avail_b = info.get("MemAvailable")
        if avail_b is None:
            avail_b = info.get("MemFree", 0) + info.get("Buffers", 0) + info.get("Cached", 0)
        used_b = max(0, total_b - avail_b)
        return {
            "ram_used_gb": round(used_b / (1024**3), 2),
            "ram_free_gb": round(avail_b / (1024**3), 2),
            "ram_total_gb": round(total_b / (1024**3), 2),
            "ram_utilization_pct": round((used_b / total_b) * 100.0, 1),
        }
    except Exception:
        return None


def _read_macos_meminfo() -> Optional[Dict[str, float]]:
    if platform.system() != "Darwin":
        return None
    try:
        total_str = subprocess.check_output(["sysctl", "-n", "hw.memsize"], text=True, timeout=2).strip()
        total_b = int(total_str)
        vm_out = subprocess.check_output(["vm_stat"], text=True, timeout=2)
        ps_match = re.search(r"page size of (\d+) bytes", vm_out)
        page_size = int(ps_match.group(1)) if ps_match else 4096

        def _pages(label: str) -> int:
            m = re.search(rf"{re.escape(label)}:\s+(\d+)\.", vm_out)
            return int(m.group(1)) if m else 0

        free_pages = _pages("Pages free") + _pages("Pages speculative") + _pages("Pages inactive")
        avail_b = min(total_b, free_pages * page_size)
        used_b = max(0, total_b - avail_b)
        return {
            "ram_used_gb": round(used_b / (1024**3), 2),
            "ram_free_gb": round(avail_b / (1024**3), 2),
            "ram_total_gb": round(total_b / (1024**3), 2),
            "ram_utilization_pct": round((used_b / total_b) * 100.0, 1) if total_b > 0 else 0.0,
        }
    except Exception:
        return None


class VRAMManager:
    """
    纯手动多模型显存（VRAM）+ 系统内存（CPU RAM）资源调度器：
    - 显存层（VRAM）与内存层（RAM）均允许多模型共存，不强制限流也不自动卸载；
    - 加载显存前必须先入驻内存；入驻内存前必须先拉取到本地高速 SSD 磁盘；
    - 退回内存保留 RAM 权重不销毁，仅手动卸载内存时归还操作系统；
    - 实时维护细分阶段文案与 0-100% 进度条。
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._state_lock = threading.RLock()
        self._probe_lock = threading.RLock()
        self._owner = threading.local()
        self._unknown = {}
        self._workload_peaks = {}
        self._last_verified = {}
        self._generations = {}
        self._transitioning = set()
        self._vram_models: Dict[str, float] = {}
        self._ram_models: Dict[str, float] = {}
        self._busy: bool = False
        self._active_model: Optional[str] = None
        self._active_task_id: Optional[str] = None
        self._active_stage: Optional[str] = None
        self._stage_observed_at = None
        self._active_progress_pct: Optional[float] = None
        self._loaders: Dict[str, Callable[[], None]] = {}
        self._unloaders: Dict[str, Callable[[], None]] = {}
        self._ram_loaders: Dict[str, Callable[[], None]] = {}
        self._ram_unloaders: Dict[str, Callable[[], None]] = {}
        self._probes: Dict[str, Callable[[], Dict[str, Any]]] = {}
        self._subservice_probes: Dict[str, Callable[[], str]] = {}
        self._op_lock = threading.Lock()
        self._op_base_message: Optional[str] = None
        self._resource_op: Dict[str, Any] = {
            "op_id": None,
            "status": "idle",
            "action": None,
            "model": None,
            "started_at": None,
            "finished_at": None,
            "elapsed_sec": None,
            "progress_pct": None,
            "message": None,
            "error": None,
        }
        self._stats_lock = threading.Lock()
        self._gpu_cache: Optional[tuple[float, Dict[str, Any]]] = None
        self._ram_cache: Optional[tuple[float, Dict[str, Any]]] = None
        self._disk_cache: Optional[tuple[float, Dict[str, Any]]] = None
        self._reconcile_cache: Optional[tuple[float, Dict[str, Dict[str, Any]]]] = None
        self._stats_ttl: float = 1.5
        self._disk_ttl: float = 10.0
        self._reconcile_ttl: float = 1.0

    def register_subservice(self, name: str, probe: Callable[[], str]) -> None:
        """注册底层守护子服务存活探针（如 comfyui、asr_daemon）。"""
        self._subservice_probes[name] = probe

    def get_subservices_status(self) -> Dict[str, str]:
        out: Dict[str, str] = {}
        for name, probe in self._subservice_probes.items():
            try:
                out[name] = str(probe() or "stopped")
            except Exception:
                out[name] = "error"
        return out

    def register_model(
        self,
        model_id: str,
        loader: Callable[[], None],
        unloader: Callable[[], None],
        ram_loader: Optional[Callable[[], None]] = None,
        ram_unloader: Optional[Callable[[], None]] = None,
        state_probe: Optional[Callable[[], Dict[str, Any]]] = None,
    ) -> None:
        """注册模型的显存加载/退回、系统内存入驻/彻底卸载及物理探针回调。"""
        with self._lock:
            self._loaders[model_id] = loader
            self._unloaders[model_id] = unloader
            if ram_loader is not None:
                self._ram_loaders[model_id] = ram_loader
            if ram_unloader is not None:
                self._ram_unloaders[model_id] = ram_unloader
            if state_probe is not None:
                self._probes[model_id] = state_probe

    def set_stage(self, stage: Optional[str], progress_pct: Optional[float] = None) -> None:
        """实时更新当前正在执行的加载/迁移/推理阶段文案与 0-100 进度百分比（未传百分比时清零旧值防假死）。"""
        pct = None if progress_pct is None else round(max(0.0, min(100.0, float(progress_pct))), 1)
        with self._state_lock:
            self._active_stage = stage
            self._stage_observed_at = time.time()
            self._active_progress_pct = pct
            task_id = self._active_task_id
        if task_id:
            from app.core.task_manager import task_manager

            task_manager.progress_tick(task_id)
        with self._op_lock:
            if (
                self._resource_op.get("status") == "running"
                and self._op_base_message
                and getattr(self._owner, "resource_op_id", None) == self._resource_op["op_id"]
            ):
                self._resource_op["message"] = (
                    f"{self._op_base_message} · {stage}" if stage else self._op_base_message
                )
                self._resource_op["progress_pct"] = pct

    def get_task_progress(self, task_id: str) -> Optional[Dict[str, Any]]:
        with self._state_lock:
            if task_id != self._active_task_id or self._active_stage is None:
                return None
            return {
                "stage": self._active_stage,
                "progress_pct": self._active_progress_pct,
                "observed_at": self._stage_observed_at,
            }

    def probe_model_state(self, model_id: str) -> Dict[str, Any]:
        """向具体模型服务探测真实物理驻留状态（支持多模型同时在 VRAM 或 RAM 共存）。"""
        with self._probe_lock:
            with self._state_lock:
                generation = self._generations.get(model_id, 0)
            try:
                probe = self._probes.get(model_id)
                if probe is None:
                    raise ValueError("模型探针尚未注册")
                real = dict(probe())
                if real.get("in_vram") and real.get("in_ram"):
                    raise ValueError("组件位置冲突")
                evidence = real.get("evidence_status", "verified")
                gpu = evidence == "verified" and bool(real.get("in_vram"))
                ram = evidence == "verified" and bool(real.get("in_ram"))
                real.update(evidence_status=evidence, in_ram=ram, in_vram=gpu)
                real.setdefault("device_detail", "cuda" if gpu else "cpu" if ram else "unloaded")
            except Exception as exc:
                real = dict(
                    in_ram=False,
                    in_vram=False,
                    device_detail="unknown",
                    evidence_status="unknown",
                    reason=str(exc),
                )
            real.update(
                generation=generation,
                observed_at=time.time(),
                inference_ready=real["in_vram"],
                phase=real.get("stage", real["device_detail"]),
                operation_id=None,
            )
            with self._op_lock:
                op = dict(self._resource_op)
            if op.get("status") == "running" and op.get("model") == model_id:
                real["operation_id"] = op.get("op_id")
            with self._state_lock:
                if generation != self._generations.get(model_id, 0) or (
                    model_id in self._transitioning and not getattr(self._owner, "transition", False)
                ):
                    previous = self._last_verified.get(model_id, {})
                    return dict(
                        in_ram=False,
                        in_vram=False,
                        inference_ready=False,
                        device_detail="transition",
                        evidence_status="unknown",
                        last_verified_at=previous.get("observed_at"),
                        last_verified_state=dict(previous),
                    )
                if real["evidence_status"] != "verified":
                    self._unknown[model_id] = real
                else:
                    self._unknown.pop(model_id, None)
                    self._last_verified[model_id] = {
                        k: real[k]
                        for k in ("observed_at", "generation", "device_detail", "in_vram", "in_ram")
                    }
                    for registry, key in ((self._ram_models, "in_ram"), (self._vram_models, "in_vram")):
                        if real[key]:
                            registry.setdefault(model_id, real["observed_at"])
                        else:
                            registry.pop(model_id, None)
                previous = self._last_verified.get(model_id, {})
                real["last_verified_at"] = previous.get("observed_at")
                if real["evidence_status"] != "verified":
                    real["last_verified_state"] = dict(previous)
            return real

    def reconcile_all_states(self, force: bool = False) -> Dict[str, Dict[str, Any]]:
        requested = time.monotonic()
        with self._probe_lock:
            with self._stats_lock:
                cache = self._reconcile_cache
                if cache and (
                    cache[0] >= requested or (not force and requested - cache[0] < self._reconcile_ttl)
                ):
                    return dict(cache[1])
            states = {mid: self.probe_model_state(mid) for mid in settings.model_specs}
            with self._stats_lock:
                self._reconcile_cache = (time.monotonic(), states)
            return dict(states)

    @property
    def vram_models(self) -> List[str]:
        with self._state_lock:
            return list(self._vram_models.keys())

    @property
    def resident_model(self) -> Optional[str]:
        """向下兼容字段：返回最近一个进入 GPU 显存的模型 ID。"""
        with self._state_lock:
            if not self._vram_models:
                return None
            return next(reversed(self._vram_models))

    @property
    def resident_since(self) -> Optional[float]:
        with self._state_lock:
            if not self._vram_models:
                return None
            mid = next(reversed(self._vram_models))
            return self._vram_models.get(mid)

    @property
    def ram_models(self) -> List[str]:
        with self._state_lock:
            return list(self._ram_models.keys())

    @property
    def is_busy(self) -> bool:
        return self._busy

    def is_in_ram(self, model_id: str) -> bool:
        return model_id in self.ram_models

    def is_in_vram(self, model_id: str) -> bool:
        return model_id in self.vram_models

    def _validate_model_id(self, model_id: str) -> None:
        if model_id not in settings.model_specs:
            raise GatewayError("invalid_model", f"未知模型标识: {model_id}", status_code=400)

    def _ensure_local_disk_ready(self, model_id: str) -> None:
        """确保模型已具备本地高速磁盘权重（未拉取到本地 SSD 直接拦截并提示）。"""
        disk_sync_manager.resolve_local_model_dir(model_id)

    def _format_model_names(self, model_ids: List[str]) -> str:
        if not model_ids:
            return "无"
        return "、".join(settings.model_specs[m].name if m in settings.model_specs else m for m in model_ids)

    def _holders(self):
        with self._state_lock:
            return dict(
                ram_models=self.ram_models, vram_models=self.vram_models, uncertain_models=list(self._unknown)
            )

    def _capacity(self, mid, tier, state, extra=None):
        spec = settings.model_specs[mid]
        stats = self.get_gpu_stats(force=True) if tier == "vram" else self.get_ram_stats(force=True)
        if tier == "vram" and not stats.get("cuda_available"):
            raise GatewayError(
                "cuda_unavailable", "当前运行环境没有可用 CUDA 设备", status_code=409, details=self._holders()
            )
        free = stats.get(tier + "_free_gb", 0)
        total = stats.get(tier + "_total_gb", 0)
        if tier == "ram" and Path("/sys/fs/cgroup/memory.max").is_file():
            limit = Path("/sys/fs/cgroup/memory.max").read_text().strip()
            if limit.isdecimal():
                used = int(Path("/sys/fs/cgroup/memory.current").read_text())
                free = min(free, max(0, int(limit) - used) / 1024**3)
        sizes = state.get("device_bytes", {})
        source = sum(
            size
            for dev, size in sizes.items()
            if (dev == "cpu" if tier == "vram" else dev.startswith("cuda"))
        )
        hint = spec.vram_hint_gb if tier == "vram" else spec.ram_hint_gb
        if tier == "ram" and not source and state.get("device_detail") == "unloaded":
            manifest = disk_sync_manager._manifest(mid)
            if manifest:
                weights = [
                    v["size"]
                    for k, v in manifest["files"].items()
                    if k.endswith((".safetensors", ".bin", ".ckpt", ".pt"))
                ]
                hint = max(hint, sum(weights) / 1024**3)
        if extra is None:
            if tier == "vram" and 0 < total < 36:
                if mid == "minimax_h3" and "managed_activation_bytes" in state:
                    extra = state["managed_activation_bytes"] / 1024**3
                elif mid == "flux3_klein" and state.get("components"):
                    extra = max(devices.get("cpu", 0) for devices in state["components"].values()) / 1024**3
            elif tier == "ram" and state.get("device_detail") in (
                "cuda:auto_offload",
                "comfyui:managed_vram",
            ):
                extra = source / 1024**3
        required = (extra if extra is not None else source / 1024**3 if source else hint) + (
            1 if tier == "vram" else 2
        )
        if (
            tier == "ram"
            and state.get("device_detail") in ("cuda:auto_offload", "comfyui:managed_vram")
            and not source
        ):
            required = 0  # Only disarm the engine. Every physical weight is already on the CPU.
        if total and free < required:
            raise GatewayError(
                tier + "_insufficient",
                f"{spec.name} 需要约 {required:.1f} GiB，余量 {free:.1f} GiB。请手动释放资源，当前占用：{self._format_model_names(self.vram_models if tier == 'vram' else self.ram_models)}",
                status_code=409,
                details=dict(
                    model=mid,
                    required_gb=required,
                    free_gb=free,
                    processes=gpu_processes(),
                    next_action="vram/unload" if tier == "vram" else "ram/unload",
                    **self._holders(),
                ),
            )

    def require_ready(self, model_id, details=None):
        self._validate_model_id(model_id)
        details = details or {}
        mids = [model_id]
        if model_id == "qwen3_asr" and (
            details.get("with_timestamps") or details.get("response_format") in ("vtt", "srt")
        ):
            mids.append("qwen3_aligner")
        with disk_sync_manager.hold(*mids):
            for mid in mids:
                try:
                    self._ensure_local_disk_ready(mid)
                    state = self.probe_model_state(mid)
                    if not state["in_vram"]:
                        raise GatewayError(
                            "model_not_in_vram",
                            "请按本地 SSD → 入驻内存 → 加载显存的顺序操作",
                            status_code=409,
                            details=dict(
                                model=mid,
                                state=state,
                                next_action="vram/preload" if state["in_ram"] else "ram/preload",
                                **self._holders(),
                            ),
                        )
                except GatewayError as exc:
                    if mid != model_id:
                        raise GatewayError(
                            "dependency_not_ready",
                            "时间戳及字幕需要手动加载独立 Aligner",
                            status_code=409,
                            details=dict(dependency=mid, cause=exc.code, **(exc.details or {})),
                        ) from exc
                    raise
        return mids

    def generations(self, mids):
        with self._state_lock:
            return {mid: self._generations.get(mid, 0) for mid in mids}

    @contextmanager
    def inference_budget(self, mid, details, observation):
        read = lambda: self.get_gpu_stats(force=True)
        stats = read()
        key = workload_key(mid, details, stats["gpu_name"])
        measured = self._workload_peaks.get(key)
        self._capacity(mid, "vram", {}, extra=measured or 0)
        observation.update(profile=key, previous_extra_gib=measured)
        try:
            with sample_usage(read, observation):
                yield
        finally:
            observed = observation.get("observed_extra_gib", 0)
            if len(self._workload_peaks) >= 512 and key not in self._workload_peaks:
                self._workload_peaks.pop(next(iter(self._workload_peaks)))
            self._workload_peaks[key] = max(measured or 0, observed)

    @contextmanager
    def execution_slot(self, check):
        while not self._lock.acquire(timeout=0.1):
            check()
        try:
            check()
            yield
        finally:
            self._lock.release()

    @contextmanager
    def acquire(self, model_id, auto_load=False, task_id=None):
        from app.core.task_manager import task_manager

        with (
            self.execution_slot(lambda: task_manager.check_cancelled(task_id)),
            disk_sync_manager.hold(model_id),
        ):
            self.require_ready(model_id)
            with self._state_lock:
                self._active_task_id = task_id
                self._busy = True
                self._active_model = model_id
            self.set_stage("GPU 推理中")
            try:
                yield
            finally:
                with self._state_lock:
                    self._busy = False
                    self._active_model = self._active_task_id = self._active_stage = (
                        self._active_progress_pct
                    ) = None
                self.probe_model_state(model_id)
                self._invalidate_stats_cache()

    @property
    def allow_cold_ram(self):
        return getattr(self._owner, "allow_cold_ram", True)

    def _transition(self, mid, target):
        self._validate_model_id(mid)
        with self._lock, disk_sync_manager.hold(mid):
            if target in ("ram", "vram"):
                self._ensure_local_disk_ready(mid)
            before = self.probe_model_state(mid)
            if self._matches(before, target):
                return before
            can_disarm = before.get("components") and (
                before.get("offload_hooks") or before.get("last_verified_state", {}).get("in_vram")
            )
            if target == "ram" and before.get("evidence_status") == "unknown" and not can_disarm:
                raise GatewayError(
                    "residency_unknown",
                    "暂时无法确认模型位置，请重试探针或手动卸载",
                    status_code=409,
                    details=before,
                )
            if target == "vram" and not before["in_ram"]:
                raise GatewayError(
                    "ram_required",
                    "请先将目标模型完整入驻内存",
                    status_code=409,
                    details=dict(model=mid, state=before),
                )
            if target in ("ram", "vram"):
                self._capacity(mid, target, before)
            with self._state_lock:
                self._generations[mid] = self._generations.get(mid, 0) + 1
                self._transitioning.add(mid)
            self._owner.transition = True
            self._owner.allow_cold_ram = target == "ram" and self._matches(before, "unloaded")
            self._invalidate_stats_cache()
            try:
                callbacks = {"ram": self._ram_loaders, "vram": self._loaders, "unloaded": self._ram_unloaders}
                callbacks[target][mid]()
                observed = self.probe_model_state(mid)
                if not self._matches(observed, target):
                    raise GatewayError(
                        "offload_incompatible"
                        if observed.get("offload_hooks")
                        else "preload_verify_failed"
                        if target == "vram"
                        else "ram_preload_verify_failed"
                        if target == "ram"
                        else "unload_verify_failed",
                        "受管组件或 CUDA 迁移钩子未通过核验，请查看组件位置"
                        if observed.get("offload_hooks")
                        else "组件未全部到达目标设备",
                        status_code=409 if observed.get("offload_hooks") else 500,
                        details=dict(model=mid, target=target, observed=observed),
                    )
                return observed
            except Exception as exc:
                rollback_error = None
                self._owner.allow_cold_ram = False
                try:
                    if target == "vram":
                        self._ram_loaders[mid]()
                    elif (
                        target == "ram"
                        and self._matches(before, "unloaded")
                        and not self._matches(self.probe_model_state(mid), "unloaded")
                    ):
                        self._ram_unloaders[mid]()
                except Exception as rollback:
                    rollback_error = str(rollback)
                observed = self.probe_model_state(mid)
                code = "out_of_memory" if _is_oom_error(exc) else getattr(exc, "code", "residency_failed")
                raise GatewayError(
                    code,
                    str(getattr(exc, "message", exc)),
                    status_code=409 if code == "out_of_memory" else getattr(exc, "status_code", 500),
                    details=dict(
                        model=mid,
                        target=target,
                        observed=observed,
                        failure_evidence=getattr(exc, "details", None),
                        rollback_error=rollback_error,
                        **self._holders(),
                    ),
                ) from exc
            finally:
                self._owner.transition = False
                self._owner.allow_cold_ram = True
                with self._state_lock:
                    self._transitioning.discard(mid)
                self._invalidate_stats_cache()

    @staticmethod
    def _matches(state, target):
        if state.get("evidence_status") != "verified":
            return False
        if target == "unloaded":
            return not state["in_vram"] and not state["in_ram"]
        return state["in_" + target] and not (target == "ram" and state.get("offload_hooks"))

    def _result(self, **data):
        return dict(resident_model=self.resident_model, **self._holders(), **data)

    def _preload_result(self, mid, tier):
        started = time.monotonic()
        observed = self._transition(mid, tier)
        result = self._result(
            model=mid,
            state=observed,
            device_detail=observed["device_detail"],
            elapsed_sec=round(time.monotonic() - started, 2),
        )
        result["loaded_model" if tier == "vram" else "ram_loaded_model"] = mid
        return result

    def preload_ram(self, model_id):
        return self._preload_result(model_id, "ram")

    def preload(self, model_id):
        return self._preload_result(model_id, "vram")

    def unload(self, model_id=None, keep_in_ram=None):
        with self._lock:
            states = self.reconcile_all_states(force=True)
            targets = (
                [model_id]
                if model_id
                else [m for m, s in states.items() if s["in_vram"] or s.get("evidence_status") != "verified"]
            )
            for mid in targets:
                if not self._matches(states[mid], "unloaded") and (
                    not self._matches(states[mid], "ram") or keep_in_ram is False
                ):
                    self._transition(mid, "unloaded" if keep_in_ram is False else "ram")
            return self._result(
                unloaded=targets,
                unloaded_models=targets,
                unloaded_model=targets[0] if len(targets) == 1 else None,
                kept_in_ram=keep_in_ram is not False,
                keep_in_ram=keep_in_ram is not False,
            )

    def unload_ram(self, model_id=None):
        with self._lock:
            states = self.reconcile_all_states(force=True)
            targets = (
                [model_id] if model_id else [m for m, s in states.items() if not self._matches(s, "unloaded")]
            )
            for mid in targets:
                self._transition(mid, "unloaded")
            return self._result(unloaded=targets, unloaded_ram_models=targets)

    def _invalidate_stats_cache(self) -> None:
        with self._stats_lock:
            self._gpu_cache = None
            self._ram_cache = None
            self._disk_cache = None
            self._reconcile_cache = None

    def get_resource_op(self) -> Dict[str, Any]:
        with self._op_lock:
            op = dict(self._resource_op)
        if op.get("status") == "running" and op.get("started_at"):
            op["heartbeat_at"] = time.time()
            op["elapsed_sec"] = round(max(0.0, time.time() - float(op["started_at"])), 1)
        if (
            op.get("status") == "running"
            and op.get("model") == "minimax_h3"
            and not getattr(self._owner, "reading_op", False)
        ):
            # Per-component phase is also available while the migration HTTP call is outstanding.
            self._owner.reading_op = True
            try:
                probe = self._probes.get("minimax_h3")
                state = probe() if probe else {}
                if state.get("stage"):
                    op["message"] = state["stage"]
            except Exception:
                pass
            finally:
                self._owner.reading_op = False
        return op

    def start_async_op(
        self,
        action: str,
        model_id: Optional[str] = None,
        keep_in_ram: Optional[bool] = None,
    ) -> Dict[str, Any]:
        """以非阻塞后台线程执行显存/内存装卸，先检繁忙态再做前置快速校验，不合规立即返回 409。"""
        if model_id is not None:
            self._validate_model_id(model_id)

        # 快速同步前置门槛校验（让前端立即收到清晰 409 提示而不是等后台线程失败）
        if action == "preload_ram":
            assert model_id is not None
            self._ensure_local_disk_ready(model_id)
            st = self.probe_model_state(model_id)
            if not st["in_vram"] and not st["in_ram"]:
                self._capacity(model_id, "ram", st)

        elif action == "preload_vram":
            assert model_id is not None
            self._ensure_local_disk_ready(model_id)
            st = self.probe_model_state(model_id)
            if not st["in_vram"]:
                if not st["in_ram"]:
                    spec_name = settings.model_specs[model_id].name
                    raise GatewayError(
                        code="ram_required",
                        message=f"{spec_name} 尚未入驻系统内存。请先点击「入驻内存」，再点击「加载显存」",
                        status_code=409,
                    )

        action_labels = {
            "preload_vram": "加载显存",
            "unload_vram": "退回内存" if (keep_in_ram is None or keep_in_ram) else "卸载显存",
            "preload_ram": "入驻内存",
            "unload_ram": "卸载内存",
        }
        label = action_labels.get(action, action)
        model_name = settings.model_specs[model_id].name if model_id else "全部模型"

        with self._op_lock:
            if self._resource_op.get("status") == "running":
                cur_msg = self._resource_op.get("message") or "资源调度操作"
                raise GatewayError(
                    code="resource_op_busy",
                    message=f"后台正在执行「{cur_msg}」，请等待完成后再操作",
                    status_code=409,
                    details=dict(self._resource_op),
                )
            op_id = f"op_{uuid.uuid4().hex[:10]}"
            base_msg = f"{model_name} · {label}"
            self._op_base_message = base_msg
            self._resource_op = {
                "op_id": op_id,
                "status": "running",
                "action": action,
                "model": model_id,
                "started_at": time.time(),
                "finished_at": None,
                "elapsed_sec": 0.0,
                "progress_pct": None,
                "message": "等待调度 · " + base_msg,
                "error": None,
            }
            snapshot = dict(self._resource_op)

        def _worker() -> None:
            t0 = time.perf_counter()
            self._owner.resource_op_id = op_id
            try:
                if action == "preload_vram":
                    assert model_id is not None
                    self.preload(model_id)
                elif action == "unload_vram":
                    self.unload(model_id, keep_in_ram=keep_in_ram)
                elif action == "preload_ram":
                    assert model_id is not None
                    self.preload_ram(model_id)
                elif action == "unload_ram":
                    self.unload_ram(model_id)
                else:
                    raise GatewayError("invalid_action", f"未知资源操作: {action}", status_code=400)

                elapsed = round(time.perf_counter() - t0, 2)
                self._invalidate_stats_cache()
                with self._op_lock:
                    self._op_base_message = None
                    self._resource_op.update(
                        {
                            "status": "succeeded",
                            "finished_at": time.time(),
                            "elapsed_sec": elapsed,
                            "progress_pct": 100.0,
                            "message": f"{model_name} {label}完成 ({elapsed}s)",
                            "error": None,
                        }
                    )
            except Exception as exc:
                elapsed = round(time.perf_counter() - t0, 2)
                err_msg = exc.message if isinstance(exc, GatewayError) else str(exc)
                logger.exception("后台资源操作失败 (%s, %s): %s", action, model_id, err_msg)
                self._invalidate_stats_cache()
                with self._op_lock:
                    self._op_base_message = None
                    self._resource_op.update(
                        {
                            "status": "failed",
                            "finished_at": time.time(),
                            "elapsed_sec": elapsed,
                            "progress_pct": None,
                            "message": f"{model_name} {label}失败",
                            "error": err_msg[:500],
                            "error_details": {
                                "code": getattr(exc, "code", "resource_failed"),
                                "details": getattr(exc, "details", {}),
                            },
                        }
                    )

            finally:
                self._owner.resource_op_id = None

        from app.core.task_manager import task_manager

        try:
            task_manager.enqueue_resource(_worker, [model_id] if model_id else sorted(settings.model_specs))
        except Exception as exc:
            with self._op_lock:
                self._resource_op.update(status="failed", error=str(exc), finished_at=time.time())
                self._op_base_message = None
            raise
        return {
            "accepted": True,
            "resource_op": snapshot,
            "resident_model": self.resident_model,
            "vram_models": self.vram_models,
            "ram_models": self.ram_models,
        }

    def get_gpu_stats(self, force: bool = False) -> Dict[str, Any]:
        now = time.monotonic()
        if not force:
            with self._stats_lock:
                if self._gpu_cache is not None and (now - self._gpu_cache[0]) < self._stats_ttl:
                    return dict(self._gpu_cache[1])

        res = _read_nvidia_smi_stats()
        if res is None:
            res = {
                "cuda_available": False,
                "gpu_name": "CPU (No CUDA)",
                "vram_used_gb": 0.0,
                "vram_free_gb": 0.0,
                "vram_total_gb": 0.0,
                "vram_utilization_pct": 0.0,
                "gpu_utilization_pct": 0.0,
            }
            torch = _try_import_torch()
            if torch is not None and torch.cuda.is_available():
                try:
                    free_b, total_b = torch.cuda.mem_get_info()
                    used_b = max(0, total_b - free_b)
                    total_gb = round(total_b / (1024**3), 2)
                    free_gb = round(free_b / (1024**3), 2)
                    used_gb = round(used_b / (1024**3), 2)
                    util_pct = round((used_b / total_b) * 100.0, 1) if total_b > 0 else 0.0
                    res = {
                        "cuda_available": True,
                        "gpu_name": torch.cuda.get_device_name(0),
                        "vram_used_gb": used_gb,
                        "vram_free_gb": free_gb,
                        "vram_total_gb": total_gb,
                        "vram_utilization_pct": util_pct,
                        "gpu_utilization_pct": 0.0,
                    }
                except Exception as exc:
                    logger.warning("读取 CUDA 显存信息失败: %s", exc)

        with self._stats_lock:
            self._gpu_cache = (now, res)
        return dict(res)

    def get_disk_stats(self, force: bool = False) -> Dict[str, Any]:
        now = time.monotonic()
        if not force:
            with self._stats_lock:
                if self._disk_cache is not None and (now - self._disk_cache[0]) < self._disk_ttl:
                    return dict(self._disk_cache[1])

        res: Dict[str, Any] = {
            "disk_used_gb": 0.0,
            "disk_free_gb": 0.0,
            "disk_total_gb": 0.0,
            "disk_utilization_pct": 0.0,
        }
        target_path = (
            "/content"
            if os.path.exists("/content")
            else str(settings.tmp_dir if settings.tmp_dir.exists() else "/")
        )
        try:
            du = shutil.disk_usage(target_path)
            if du.total > 0:
                res = {
                    "disk_used_gb": round(du.used / (1024**3), 2),
                    "disk_free_gb": round(du.free / (1024**3), 2),
                    "disk_total_gb": round(du.total / (1024**3), 2),
                    "disk_utilization_pct": round((du.used / du.total) * 100.0, 1),
                }
        except Exception:
            pass

        with self._stats_lock:
            self._disk_cache = (now, res)
        return dict(res)

    def get_ram_stats(self, force: bool = False) -> Dict[str, Any]:
        now = time.monotonic()
        if not force:
            with self._stats_lock:
                if self._ram_cache is not None and (now - self._ram_cache[0]) < self._stats_ttl:
                    return dict(self._ram_cache[1])

        res: Optional[Dict[str, Any]] = _read_linux_meminfo()
        if res is None:
            try:
                import psutil  # type: ignore

                vm = psutil.virtual_memory()
                used_b = max(0, vm.total - vm.available)
                res = {
                    "ram_used_gb": round(used_b / (1024**3), 2),
                    "ram_free_gb": round(vm.available / (1024**3), 2),
                    "ram_total_gb": round(vm.total / (1024**3), 2),
                    "ram_utilization_pct": round(float(vm.percent), 1),
                }
            except Exception:
                res = _read_macos_meminfo()
        if res is None:
            res = {
                "ram_used_gb": 0.0,
                "ram_free_gb": 0.0,
                "ram_total_gb": 0.0,
                "ram_utilization_pct": 0.0,
            }

        with self._stats_lock:
            self._ram_cache = (now, res)
        return dict(res)

    def get_status_snapshot(self, force: bool = False) -> Dict[str, Any]:
        states = self.reconcile_all_states(force=force)
        gpu = self.get_gpu_stats(force=force)
        ram = self.get_ram_stats(force=force)
        disk = self.get_disk_stats(force=force)
        return {
            **gpu,
            **ram,
            **disk,
            "resident_model": self.resident_model,
            "resident_since": self.resident_since,
            "model_states": states,
            "vram_models": self.vram_models,
            "ram_models": self.ram_models,
            "uncertain_models": [m for m, v in states.items() if v["evidence_status"] != "verified"],
            "busy": self._busy,
            "active_model": self._active_model,
            "busy_detail": self._active_stage,
            "busy_progress_pct": self._active_progress_pct,
            "resource_op": self.get_resource_op(),
            "disk_ops": disk_sync_manager.get_all_sync_states(),
            "subservices": self.get_subservices_status(),
        }


vram_manager = VRAMManager()

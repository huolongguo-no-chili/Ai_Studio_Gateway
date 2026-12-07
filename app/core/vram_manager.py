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
import platform
import re
import shutil
import subprocess
import threading
import time
import uuid
from contextlib import contextmanager
from typing import Any, Callable, Dict, Iterator, List, Optional

from app.config import settings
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
        self._state_lock = threading.Lock()
        self._vram_models: Dict[str, float] = {}
        self._ram_models: Dict[str, float] = {}
        self._busy: bool = False
        self._active_model: Optional[str] = None
        self._active_task_id: Optional[str] = None
        self._active_stage: Optional[str] = None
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
            self._active_progress_pct = pct
        with self._op_lock:
            if self._resource_op.get("status") == "running" and self._op_base_message:
                self._resource_op["message"] = (
                    f"{self._op_base_message} · {stage}" if stage else self._op_base_message
                )
                self._resource_op["progress_pct"] = pct

    def get_task_progress(self, task_id: str) -> Optional[Dict[str, Any]]:
        with self._state_lock:
            if task_id != self._active_task_id or self._active_stage is None:
                return None
            return {"stage": self._active_stage, "progress_pct": self._active_progress_pct}

    def probe_model_state(self, model_id: str) -> Dict[str, Any]:
        """向具体模型服务探测真实物理驻留状态（支持多模型同时在 VRAM 或 RAM 共存）。"""
        probe = self._probes.get(model_id)
        if probe is None:
            in_v = model_id in self._vram_models
            in_r = (model_id in self._ram_models) and not in_v
            return {
                "in_vram": in_v,
                "in_ram": in_r,
                "device_detail": "vram" if in_v else ("ram" if in_r else "unloaded"),
            }
        try:
            real = probe()
        except Exception as exc:
            logger.warning("探针检查模型 %s 失败: %s", model_id, exc)
            real = {"in_vram": False, "in_ram": False, "device_detail": "error"}

        in_vram = bool(real.get("in_vram"))
        # 单模型状态互斥：已在显存驻留时不再同时标为纯内存态
        in_ram = bool(real.get("in_ram")) and not in_vram
        if not self._busy:
            with self._state_lock:
                if not self._busy:
                    if in_vram:
                        self._vram_models.setdefault(model_id, time.time())
                        self._ram_models.pop(model_id, None)
                    else:
                        self._vram_models.pop(model_id, None)
                        if in_ram:
                            self._ram_models.setdefault(model_id, time.time())
                        else:
                            self._ram_models.pop(model_id, None)
        return {
            "in_vram": in_vram,
            "in_ram": in_ram,
            "device_detail": str(
                real.get("device_detail") or ("vram" if in_vram else ("ram" if in_ram else "unloaded"))
            ),
        }

    def reconcile_all_states(self, force: bool = False) -> Dict[str, Dict[str, Any]]:
        """对全部注册模型执行真实状态探针并返回精确映射（带 1s 合并缓存防并发双打）。"""
        now = time.monotonic()
        if not force:
            with self._stats_lock:
                if (
                    self._reconcile_cache is not None
                    and (now - self._reconcile_cache[0]) < self._reconcile_ttl
                ):
                    return {k: dict(v) for k, v in self._reconcile_cache[1].items()}

        states: Dict[str, Dict[str, Any]] = {}
        for mid in settings.model_specs:
            states[mid] = self.probe_model_state(mid)
        with self._stats_lock:
            self._reconcile_cache = (now, {k: dict(v) for k, v in states.items()})
        return states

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
        return model_id in self._ram_models

    def is_in_vram(self, model_id: str) -> bool:
        return model_id in self._vram_models

    def _validate_model_id(self, model_id: str) -> None:
        if model_id not in settings.model_specs:
            raise GatewayError("invalid_model", f"未知模型标识: {model_id}", status_code=400)

    def _ensure_local_disk_ready(self, model_id: str) -> None:
        """确保模型已具备本地高速磁盘权重（未拉取到本地 SSD 直接拦截并提示）。"""
        disk_sync_manager.resolve_local_model_dir(model_id)

    def _format_model_names(self, model_ids: List[str]) -> str:
        if not model_ids:
            return "无"
        return "、".join(
            settings.model_specs[m].name if m in settings.model_specs else m
            for m in model_ids
        )

    def _check_ram_headroom(self, model_id: str) -> None:
        """入驻内存前校验剩余系统内存；不足时明确提示手动卸载，绝不自动卸载已有内存模型。"""
        spec = settings.model_specs[model_id]
        ram = self.get_ram_stats(force=True)
        total_gb = float(ram.get("ram_total_gb") or 0.0)
        free_gb = float(ram.get("ram_free_gb") or 0.0)
        if total_gb <= 0:
            return
        # 仅当剩余可用内存明显低于模型需求（保留 2.5GB OS 余量）时拦截提醒
        required_gb = max(1.0, spec.ram_hint_gb * 0.72)
        if free_gb < required_gb + 2.0:
            held = self._format_model_names(self.ram_models + self.vram_models)
            raise GatewayError(
                code="ram_insufficient",
                message=(
                    f"系统可用内存不足以入驻 {spec.name}（当前空闲 {free_gb:.1f} GB，预估需 ~{spec.ram_hint_gb:.1f} GB）。"
                    f"当前已占用模型：{held}，请先手动「卸载内存」释放空间后再试"
                ),
                status_code=409,
                details={
                    "model": model_id,
                    "ram_free_gb": free_gb,
                    "ram_hint_gb": spec.ram_hint_gb,
                    "ram_models": self.ram_models,
                    "vram_models": self.vram_models,
                },
            )

    def _check_vram_headroom(self, model_id: str) -> None:
        """推入显存前校验剩余物理显存；不足时绝不自动卸载其他显存模型，而是清晰引导手动退回内存。"""
        spec = settings.model_specs[model_id]
        gpu = self.get_gpu_stats(force=True)
        if not gpu.get("cuda_available"):
            return
        total_gb = float(gpu.get("vram_total_gb") or 0.0)
        free_gb = float(gpu.get("vram_free_gb") or 0.0)
        if total_gb <= 0:
            return

        # L4 (<36GB) 上 FLUX.3 走 auto_cpu_offload，激活只需较少显存工作空间
        if model_id == "flux3_klein" and total_gb < 36.0:
            need_gb = 3.5
        elif model_id == "minimax_h3" and total_gb < 36.0:
            need_gb = 12.0
        else:
            need_gb = max(1.0, spec.vram_hint_gb * 0.78)

        if free_gb < need_gb:
            held = self._format_model_names(self.vram_models)
            raise GatewayError(
                code="vram_insufficient",
                message=(
                    f"GPU 剩余显存不足以加载 {spec.name}（当前空闲 {free_gb:.2f} GB，预估需 ~{spec.vram_hint_gb:.1f} GB）。"
                    f"当前显存驻留：{held}，请先手动将不需要的模型「退回内存」腾出显存后再试"
                ),
                status_code=409,
                details={
                    "model": model_id,
                    "vram_free_gb": free_gb,
                    "vram_hint_gb": spec.vram_hint_gb,
                    "vram_models": self.vram_models,
                },
            )

    @contextmanager
    def acquire(
        self,
        model_id: str,
        auto_load: bool = False,
        task_id: Optional[str] = None,
    ) -> Iterator[None]:
        """
        独占获取 GPU 计算执行权（纯手动严格模式）：
        - 绝不自动卸载任何其他显存/内存模型；
        - 若目标模型尚未在显存中驻留，直接抛出清晰 409 操作指引（按：磁盘 → 内存 → 显存）。
        """
        self._validate_model_id(model_id)
        spec_name = settings.model_specs[model_id].name

        def _emit_task(stage: str, msg: str, status: str = "info") -> None:
            if not task_id:
                return
            try:
                from app.core.task_manager import task_manager

                task_manager.add_event(task_id, stage, msg, status=status)
            except Exception:
                pass

        acquired = self._lock.acquire(blocking=False)
        if not acquired:
            op = self.get_resource_op()
            holder_desc = (
                op.get("message")
                if op.get("status") == "running" and op.get("message")
                else (
                    f"{settings.model_specs[self._active_model].name}"
                    + (f"（{self._active_stage}）" if self._active_stage else "")
                    if self._active_model in settings.model_specs
                    else "前序 GPU 操作"
                )
            )
            _emit_task("等待调度", f"等待前序 GPU 操作完成：{holder_desc}")
            wait_t0 = time.perf_counter()
            self._lock.acquire()
            waited = round(time.perf_counter() - wait_t0, 1)
            _emit_task("获取执行权", f"已获得 GPU 执行权（等待 {waited}s）")

        try:
            self._busy = True
            self._active_model = model_id
            with self._state_lock:
                self._active_task_id = task_id
                self._active_stage = None
                self._active_progress_pct = None
            try:
                # 推理前实时探针校验：必须已手动加载至显存，绝不隐式加载或卸载其他模型
                probe_res = self.probe_model_state(model_id)
                if not probe_res["in_vram"]:
                    if probe_res["in_ram"]:
                        raise GatewayError(
                            code="model_not_in_vram",
                            message=f"{spec_name} 当前在系统内存中，尚未加载至显存。请先手动点击「加载显存」后再执行推理",
                            status_code=409,
                            details={"model": model_id, "state": "ram", "vram_models": self.vram_models},
                        )
                    disk_st = disk_sync_manager.check_local_disk_status(model_id, force=False)
                    if not disk_st["local_disk_ready"]:
                        raise GatewayError(
                            code="local_disk_not_ready",
                            message=f"{spec_name} 尚未拉取到本地磁盘。请按顺序操作：① 拉取到磁盘 → ② 入驻内存 → ③ 加载显存",
                            status_code=409,
                            details={"model": model_id, "state": "drive_only"},
                        )
                    raise GatewayError(
                        code="model_not_in_vram",
                        message=f"{spec_name} 尚未入驻内存和显存。请先点击「入驻内存」，再点击「加载显存」后执行推理",
                        status_code=409,
                        details={"model": model_id, "state": "local_disk", "vram_models": self.vram_models},
                    )

                self._vram_models.setdefault(model_id, time.time())
                self._ram_models.pop(model_id, None)
                self.set_stage("GPU 推理中", progress_pct=None)
                yield
            finally:
                self._busy = False
                self._active_model = None
                with self._state_lock:
                    self._active_task_id = None
                    self._active_stage = None
                    self._active_progress_pct = None
        finally:
            self._lock.release()

    def mark_resident(self, model_id: str) -> None:
        with self._lock:
            self._vram_models[model_id] = time.time()
            self._ram_models.pop(model_id, None)

    def preload_ram(self, model_id: str) -> Dict[str, Any]:
        """
        将指定模型入驻系统内存（CPU RAM）：
        - 若模型当前在 GPU 显存中：安全退回至系统内存保留（释放显存，不丢内存）；
        - 若模型未加载：强制校验已拉取到本地高速 SSD 磁盘 + 剩余 RAM 足够，再从本地 SSD 读入内存；
        - 绝不自动卸载其他任何内存或显存模型。
        """
        self._validate_model_id(model_id)
        spec_name = settings.model_specs[model_id].name

        t0 = time.perf_counter()
        with self._lock:
            probe_before = self.probe_model_state(model_id)
            if probe_before["in_ram"]:
                self._ram_models.setdefault(model_id, time.time())
                return {
                    "ram_loaded_model": model_id,
                    "resident_model": self.resident_model,
                    "vram_models": self.vram_models,
                    "ram_models": self.ram_models,
                    "device_detail": probe_before["device_detail"],
                    "elapsed_sec": 0.0,
                    "vram": self.get_gpu_stats(force=True),
                    "ram": self.get_ram_stats(force=True),
                }

            if not probe_before["in_vram"]:
                # 新加载入内存前：严格校验本地 SSD 已拉取 + 剩余系统内存充足
                self._ensure_local_disk_ready(model_id)
                self._check_ram_headroom(model_id)

            self._busy = True
            self._active_model = model_id
            self.set_stage("从显存退回内存" if probe_before["in_vram"] else "从本地磁盘读取入内存", progress_pct=5.0)
            try:
                ram_loader = self._ram_loaders.get(model_id)
                if ram_loader is not None:
                    logger.info("正在将模型入驻/退回系统内存 (RAM): %s", model_id)
                    ram_loader()
                else:
                    raise GatewayError("ram_loader_missing", f"模型 {spec_name} 未注册内存加载器", status_code=500)
                self._vram_models.pop(model_id, None)
                self._ram_models[model_id] = time.time()
                free_cuda_memory()
                self.set_stage("校验内存驻留状态", progress_pct=96.0)
            except GatewayError:
                raise
            except Exception as exc:
                if _is_oom_error(exc):
                    free_ram_memory()
                    held = self._format_model_names(self.ram_models + self.vram_models)
                    raise GatewayError(
                        code="ram_oom",
                        message=f"入驻 {spec_name} 时系统内存不足（OOM），请先手动卸载部分已常驻模型（{held}）后再试",
                        status_code=409,
                    ) from exc
                raise
            finally:
                self._busy = False
                self._active_model = None
                self._active_stage = None
                self._active_progress_pct = None

            # 锁内原子物理探针验收
            probe_res = self.probe_model_state(model_id)
            if not probe_res["in_ram"]:
                self._ram_models.pop(model_id, None)
                raise GatewayError(
                    code="ram_preload_verify_failed",
                    message=f"模型 {spec_name} 入驻内存后探针校验未生效（当前状态: {probe_res['device_detail']}）",
                    status_code=500,
                )
            self._invalidate_stats_cache()
            elapsed = round(time.perf_counter() - t0, 2)
            return {
                "ram_loaded_model": model_id,
                "resident_model": self.resident_model,
                "vram_models": self.vram_models,
                "ram_models": self.ram_models,
                "device_detail": probe_res["device_detail"],
                "elapsed_sec": elapsed,
                "vram": self.get_gpu_stats(force=True),
                "ram": self.get_ram_stats(force=True),
            }

    def preload(self, model_id: str) -> Dict[str, Any]:
        """
        将已在系统内存中的模型推入 GPU 显存（VRAM）：
        - 严格禁止绕过内存直接加载进显存（未在 RAM 中直接返回 409 ram_required）；
        - 支持显存多模型共存，绝不自动卸载其他显存模型；
        - 若显存不足或迁入时 CUDA OOM，自动回滚保留原内存权重并提示用户手动退回其他显存模型。
        """
        self._validate_model_id(model_id)
        spec_name = settings.model_specs[model_id].name

        t0 = time.perf_counter()
        with self._lock:
            probe_before = self.probe_model_state(model_id)
            if probe_before["in_vram"]:
                self._vram_models.setdefault(model_id, time.time())
                self._ram_models.pop(model_id, None)
                return {
                    "loaded_model": model_id,
                    "resident_model": self.resident_model,
                    "vram_models": self.vram_models,
                    "ram_models": self.ram_models,
                    "device_detail": probe_before["device_detail"],
                    "elapsed_sec": 0.0,
                    "vram": self.get_gpu_stats(force=True),
                    "ram": self.get_ram_stats(force=True),
                }

            # 强制先拉磁盘、再入内存，才允许推入显存
            self._ensure_local_disk_ready(model_id)
            if not probe_before["in_ram"]:
                raise GatewayError(
                    code="ram_required",
                    message=f"{spec_name} 尚未入驻系统内存。请先点击「入驻内存」将权重从本地磁盘加载进内存，再点击「加载显存」",
                    status_code=409,
                    details={"model": model_id, "ram_models": self.ram_models, "vram_models": self.vram_models},
                )

            # 检查显存余量，不足直接提示手动退回其他模型（绝不自动卸载）
            self._check_vram_headroom(model_id)

            self._busy = True
            self._active_model = model_id
            self.set_stage("从系统内存迁入 GPU 显存", progress_pct=15.0)
            try:
                loader = self._loaders.get(model_id)
                if loader is None:
                    raise GatewayError("vram_loader_missing", f"模型 {spec_name} 未注册显存加载器", status_code=500)
                logger.info("正在将模型从系统内存迁入 GPU 显存: %s", model_id)
                loader()
                self._vram_models[model_id] = time.time()
                self._ram_models.pop(model_id, None)
                self.set_stage("校验显存驻留状态", progress_pct=96.0)
            except GatewayError:
                raise
            except Exception as exc:
                if _is_oom_error(exc):
                    # 发生 CUDA OOM 时尽量安全迁回 CPU RAM，保留内存里的权重不白加载
                    ram_loader = self._ram_loaders.get(model_id)
                    if ram_loader is not None:
                        try:
                            ram_loader()
                            self._ram_models[model_id] = time.time()
                        except Exception:
                            pass
                    self._vram_models.pop(model_id, None)
                    free_cuda_memory()
                    held = self._format_model_names(self.vram_models)
                    raise GatewayError(
                        code="vram_oom",
                        message=(
                            f"加载 {spec_name} 至显存时发生 CUDA 显存不足（已保留在系统内存中）。"
                            f"当前显存驻留：{held}，请先手动将部分模型「退回内存」释放显存后再试"
                        ),
                        status_code=409,
                        details={"model": model_id, "vram_models": self.vram_models},
                    ) from exc
                raise
            finally:
                self._busy = False
                self._active_model = None
                self._active_stage = None
                self._active_progress_pct = None

            # 锁内原子物理探针验收
            probe_res = self.probe_model_state(model_id)
            if not probe_res["in_vram"]:
                self._vram_models.pop(model_id, None)
                if probe_res["in_ram"]:
                    self._ram_models[model_id] = time.time()
                raise GatewayError(
                    code="preload_verify_failed",
                    message=f"模型 {spec_name} 加载显存后探针校验未生效（当前状态: {probe_res['device_detail']}）",
                    status_code=500,
                )
            self._invalidate_stats_cache()
            elapsed = round(time.perf_counter() - t0, 2)
            return {
                "loaded_model": model_id,
                "resident_model": self.resident_model,
                "vram_models": self.vram_models,
                "ram_models": self.ram_models,
                "device_detail": probe_res["device_detail"],
                "elapsed_sec": elapsed,
                "vram": self.get_gpu_stats(force=True),
                "ram": self.get_ram_stats(force=True),
            }

    def unload(
        self, model_id: Optional[str] = None, keep_in_ram: Optional[bool] = True
    ) -> Dict[str, Any]:
        """
        手动从 GPU 显存卸下指定模型（或全部显存模型）：
        - 默认 keep_in_ram=True：安全退回至系统内存 RAM 保留，立刻释放显存且不销毁内存权重；
        - 仅当显式传 keep_in_ram=False 时彻底销毁。
        """
        should_keep = True if keep_in_ram is None else bool(keep_in_ram)
        with self._lock:
            self._busy = True
            self._active_model = model_id
            self.set_stage("正在将模型退回内存并释放显存" if should_keep else "正在卸载显存模型", progress_pct=20.0)
            unloaded_list: List[str] = []
            try:
                targets = [model_id] if model_id is not None else list(self._vram_models.keys())
                for mid in targets:
                    self._validate_model_id(mid)
                    probe_st = self.probe_model_state(mid)
                    if not probe_st["in_vram"] and mid not in self._vram_models:
                        continue
                    if should_keep and mid in self._ram_loaders:
                        logger.info("手动将模型从 GPU 显存退回系统内存保留: %s", mid)
                        try:
                            self._ram_loaders[mid]()
                            self._vram_models.pop(mid, None)
                            self._ram_models[mid] = time.time()
                            unloaded_list.append(mid)
                            continue
                        except Exception as exc:
                            logger.warning("模型 %s 退回内存失败，改用显存卸载: %s", mid, exc)
                    unloader = self._unloaders.get(mid)
                    if unloader is not None:
                        try:
                            unloader()
                        except Exception as exc:
                            logger.warning("卸载模型 %s 显存异常: %s", mid, exc)
                    self._vram_models.pop(mid, None)
                    if not should_keep:
                        self._ram_models.pop(mid, None)
                    unloaded_list.append(mid)

                free_cuda_memory()
                if not should_keep:
                    free_ram_memory()
                self._invalidate_stats_cache()
            finally:
                self._busy = False
                self._active_model = None
                self._active_stage = None
                self._active_progress_pct = None

            return {
                "unloaded_model": unloaded_list[0] if len(unloaded_list) == 1 else None,
                "unloaded_models": unloaded_list,
                "kept_in_ram": should_keep,
                "resident_model": self.resident_model,
                "vram_models": self.vram_models,
                "ram_models": self.ram_models,
                "vram": self.get_gpu_stats(force=True),
                "ram": self.get_ram_stats(force=True),
            }

    def unload_ram(self, model_id: Optional[str] = None) -> Dict[str, Any]:
        """手动彻底卸载指定模型或全部模型的系统内存（若同时在显存也一并清理）并归还 OS。"""
        with self._lock:
            self._busy = True
            self._active_model = model_id
            self.set_stage("正在彻底卸载内存并归还操作系统", progress_pct=25.0)
            released: List[str] = []
            try:
                if model_id is not None:
                    self._validate_model_id(model_id)
                    was_tracked = model_id in self._ram_models or model_id in self._vram_models
                    self._vram_models.pop(model_id, None)
                    self._ram_models.pop(model_id, None)
                    ram_unloader = self._ram_unloaders.get(model_id) or self._unloaders.get(model_id)
                    if ram_unloader is not None:
                        logger.info("手动彻底卸载模型内存: %s", model_id)
                        try:
                            ram_unloader()
                        except Exception as exc:
                            logger.warning("卸载模型内存 %s 异常: %s", model_id, exc)
                    if was_tracked:
                        released.append(model_id)
                else:
                    targets = list(dict.fromkeys(list(self._ram_models.keys()) + list(self._vram_models.keys())))
                    self._ram_models.clear()
                    self._vram_models.clear()
                    all_ids = set(self._unloaders.keys()) | set(self._ram_unloaders.keys())
                    for mid in all_ids:
                        fn = self._ram_unloaders.get(mid) or self._unloaders.get(mid)
                        if fn is not None:
                            try:
                                fn()
                            except Exception as exc:
                                logger.warning("批量清空内存时卸载 %s 异常: %s", mid, exc)
                    released = targets

                free_cuda_memory()
                free_ram_memory()
                self._invalidate_stats_cache()
            finally:
                self._busy = False
                self._active_model = None
                self._active_stage = None
                self._active_progress_pct = None

            return {
                "unloaded_ram_models": released,
                "resident_model": self.resident_model,
                "vram_models": self.vram_models,
                "ram_models": self.ram_models,
                "vram": self.get_gpu_stats(force=True),
                "ram": self.get_ram_stats(force=True),
            }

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
            op["elapsed_sec"] = round(max(0.0, time.time() - float(op["started_at"])), 1)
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

        # 优先快速拦截并发繁忙态，避免无谓触发磁盘与探针 I/O
        with self._op_lock:
            if self._resource_op.get("status") == "running":
                cur_msg = self._resource_op.get("message") or "资源调度操作"
                raise GatewayError(
                    code="resource_op_busy",
                    message=f"后台正在执行「{cur_msg}」，请等待完成后再操作",
                    status_code=409,
                    details=dict(self._resource_op),
                )
            if self._busy:
                active = (
                    settings.model_specs[self._active_model].name
                    if self._active_model in settings.model_specs
                    else (self._active_model or "模型")
                )
                raise GatewayError(
                    code="gpu_busy",
                    message=f"当前正在执行 {active} 推理或调度，请稍候或先停止任务后再操作",
                    status_code=409,
                )

        # 快速同步前置门槛校验（让前端立即收到清晰 409 提示而不是等后台线程失败）
        if action == "preload_ram":
            assert model_id is not None
            st = self.probe_model_state(model_id)
            if not st["in_vram"] and not st["in_ram"]:
                self._ensure_local_disk_ready(model_id)
                self._check_ram_headroom(model_id)
        elif action == "preload_vram":
            assert model_id is not None
            st = self.probe_model_state(model_id)
            if not st["in_vram"]:
                self._ensure_local_disk_ready(model_id)
                if not st["in_ram"]:
                    spec_name = settings.model_specs[model_id].name
                    raise GatewayError(
                        code="ram_required",
                        message=f"{spec_name} 尚未入驻系统内存。请先点击「入驻内存」，再点击「加载显存」",
                        status_code=409,
                    )
                self._check_vram_headroom(model_id)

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
            if self._busy:
                active = (
                    settings.model_specs[self._active_model].name
                    if self._active_model in settings.model_specs
                    else (self._active_model or "模型")
                )
                raise GatewayError(
                    code="gpu_busy",
                    message=f"当前正在执行 {active} 推理或调度，请稍候或先停止任务后再操作",
                    status_code=409,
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
                "progress_pct": 0.0,
                "message": base_msg,
                "error": None,
            }
            snapshot = dict(self._resource_op)

        def _worker() -> None:
            t0 = time.perf_counter()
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
                        }
                    )

        threading.Thread(target=_worker, daemon=True, name=f"res-{op_id}").start()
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
        target_path = "/content" if os.path.exists("/content") else str(settings.tmp_dir if settings.tmp_dir.exists() else "/")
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
        self.reconcile_all_states(force=force)
        gpu = self.get_gpu_stats(force=force)
        ram = self.get_ram_stats(force=force)
        disk = self.get_disk_stats(force=force)
        return {
            **gpu,
            **ram,
            **disk,
            "resident_model": self.resident_model,
            "resident_since": self.resident_since,
            "vram_models": self.vram_models,
            "ram_models": self.ram_models,
            "busy": self._busy,
            "active_model": self._active_model,
            "busy_detail": self._active_stage,
            "busy_progress_pct": self._active_progress_pct,
            "resource_op": self.get_resource_op(),
            "disk_ops": disk_sync_manager.get_all_sync_states(),
            "subservices": self.get_subservices_status(),
        }


vram_manager = VRAMManager()

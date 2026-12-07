"""线程安全/异步安全的全局双层资源调度器（GPU 显存 VRAM + 系统内存 CPU RAM 分开控制）。"""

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


def _read_nvidia_smi_stats() -> Optional[Dict[str, Any]]:
    """
    通过 nvidia-smi 直接读取物理 GPU 型号、显存与实时算力利用率：
    - 避免在主网关进程提前初始化 PyTorch CUDA Context（可省出 ~0.5-0.65 GB 显存）；
    - 准确统计 ComfyUI 与 Python 3.12 ASR 守护子进程的整卡物理显存总占用。
    """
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
                    info[key] = int(parts[1]) * 1024  # kB -> bytes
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
    双层显存（VRAM）+ 系统内存（CPU RAM）资源调度器。
    - 显存层（VRAM）：单卡 22GB+ 严格互斥，同一时间至多 1 个模型驻留显存；
    - 内存层（CPU RAM）：允许用户按需将指定模型常驻在系统内存（0 显存占用），
      随时一键加载至显存、从显存撤回内存，或彻底从内存卸载并归还操作系统。
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._resident_model: Optional[str] = None
        self._resident_since: Optional[float] = None
        self._ram_models: Dict[str, float] = {}
        self._busy: bool = False
        self._active_model: Optional[str] = None
        self._active_stage: Optional[str] = None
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
        """注册模型的显存加载/卸载、系统内存入驻/卸载及真实物理状态探针回调。"""
        with self._lock:
            self._loaders[model_id] = loader
            self._unloaders[model_id] = unloader
            if ram_loader is not None:
                self._ram_loaders[model_id] = ram_loader
            if ram_unloader is not None:
                self._ram_unloaders[model_id] = ram_unloader
            if state_probe is not None:
                self._probes[model_id] = state_probe

    def probe_model_state(self, model_id: str) -> Dict[str, Any]:
        """
        向具体模型服务探测真实物理驻留状态（进程是否存活、权重对象是否存在、实际在 CUDA 还是 CPU），
        若进程异常崩溃或未真正加载，自动纠偏内部状态，杜绝假“驻留/常驻”显示。
        """
        probe = self._probes.get(model_id)
        if probe is None:
            return {
                "in_vram": self._resident_model == model_id,
                "in_ram": model_id in self._ram_models,
                "device_detail": "vram" if self._resident_model == model_id else ("ram" if model_id in self._ram_models else "unloaded"),
            }
        try:
            real = probe()
        except Exception as exc:
            logger.warning("探针检查模型 %s 失败: %s", model_id, exc)
            real = {"in_vram": False, "in_ram": False, "device_detail": "error"}

        in_vram = bool(real.get("in_vram"))
        # 严格单模型互斥：已在 GPU 显存驻留时不再同时标记为 RAM 常驻
        in_ram = bool(real.get("in_ram")) and not in_vram
        # 仅在非加载/执行繁忙期间自动纠偏，避免并发加载中途误清状态
        if not self._busy:
            if in_vram:
                if self._resident_model != model_id:
                    self._resident_model = model_id
                    self._resident_since = self._resident_since or time.time()
                self._ram_models.pop(model_id, None)
            else:
                if self._resident_model == model_id:
                    self._resident_model = None
                    self._resident_since = None
                if in_ram:
                    if model_id not in self._ram_models:
                        self._ram_models[model_id] = time.time()
                else:
                    self._ram_models.pop(model_id, None)
        return {
            "in_vram": in_vram,
            "in_ram": in_ram,
            "device_detail": str(real.get("device_detail") or ("vram" if in_vram else ("ram" if in_ram else "unloaded"))),
        }

    def set_stage(self, stage: Optional[str]) -> None:
        """实时更新当前正在执行的加载/卸载/缓存细分阶段，供顶栏与轮询接口透出进度。"""
        self._active_stage = stage
        with self._op_lock:
            if self._resource_op.get("status") == "running" and self._op_base_message:
                self._resource_op["message"] = (
                    f"{self._op_base_message} · {stage}" if stage else self._op_base_message
                )

    def reconcile_all_states(self, force: bool = False) -> Dict[str, Dict[str, Any]]:
        """对全部注册模型执行真实状态探针并返回精确映射（带 1s 合并缓存，避免 health/models 并发双打）。"""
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
    def resident_model(self) -> Optional[str]:
        return self._resident_model

    @property
    def ram_models(self) -> List[str]:
        return list(self._ram_models.keys())

    @property
    def is_busy(self) -> bool:
        return self._busy

    def is_in_ram(self, model_id: str) -> bool:
        return model_id in self._ram_models

    def _validate_model_id(self, model_id: str) -> None:
        if model_id not in settings.model_specs:
            raise GatewayError("invalid_model", f"未知模型标识: {model_id}", status_code=400)

    def _ensure_disk_ready(self, model_id: str) -> None:
        disk = settings.check_model_disk_status(model_id)
        if not disk["disk_ready"]:
            raise GatewayError(
                code="model_not_ready",
                message=f"模型权重未就绪: {model_id}",
                status_code=503,
                details=disk,
            )

    def _unload_current_vram_locked(
        self,
        target_model: Optional[str] = None,
        keep_in_ram: Optional[bool] = None,
    ) -> Optional[str]:
        """在持有锁的情况下释放当前 GPU 显存驻留模型。"""
        current = self._resident_model
        if current is None:
            return None
        if target_model is not None and current == target_model:
            return None

        should_keep_ram = (
            keep_in_ram if keep_in_ram is not None else (current in self._ram_models)
        )
        ram_loader = self._ram_loaders.get(current)

        if should_keep_ram and ram_loader is not None:
            logger.info("将模型从 GPU 显存撤回至系统内存常驻: %s -> 目标: %s", current, target_model or "none")
            try:
                ram_loader()
                self._ram_models.setdefault(current, time.time())
            except Exception as exc:
                logger.warning("模型 %s 撤回系统内存失败，改为彻底卸载: %s", current, exc)
                self._ram_models.pop(current, None)
                unloader = self._unloaders.get(current)
                if unloader is not None:
                    try:
                        unloader()
                    except Exception:
                        pass
        else:
            unloader = self._unloaders.get(current)
            logger.info("正在从显存卸载当前驻留模型: %s -> 目标: %s", current, target_model or "none")
            if unloader is not None:
                try:
                    unloader()
                except Exception as exc:
                    logger.warning("卸载模型 %s 时出现异常: %s", current, exc)
            if keep_in_ram is False:
                self._ram_models.pop(current, None)

        self._resident_model = None
        self._resident_since = None
        free_cuda_memory()
        if not should_keep_ram:
            free_ram_memory()
        return current

    @contextmanager
    def acquire(
        self,
        model_id: str,
        auto_load: bool = True,
        task_id: Optional[str] = None,
    ) -> Iterator[None]:
        """
        独占获取 GPU 执行权，并确保目标模型处于显存热驻留状态。
        切换模型前自动释放旧显存模型（若其已入驻 RAM 则自动撤回 RAM，否则彻底清理）；
        传入 task_id 时会将等锁、切模型、冷加载实时写入任务时间线，杜绝“静默卡死”假象。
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

        # 非阻塞试探锁：若前序操作正占着 GPU 锁，立刻记录等锁原因到任务时间线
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
                    else "前序 GPU 调度操作"
                )
            )
            _emit_task("等待调度", f"等待前序操作释放 GPU 锁：{holder_desc}")
            wait_t0 = time.perf_counter()
            self._lock.acquire()
            waited = round(time.perf_counter() - wait_t0, 1)
            _emit_task("获取执行权", f"已获得 GPU 调度锁（等待 {waited}s）")

        try:
            self._busy = True
            self._active_model = model_id
            self._active_stage = None
            was_resident = self._resident_model == model_id
            try:
                if not was_resident:
                    prev_model = self._resident_model
                    if prev_model is not None and prev_model != model_id:
                        prev_name = settings.model_specs[prev_model].name
                        self.set_stage(f"卸载旧模型 {prev_name}")
                        _emit_task("切换显存", f"正在释放旧显存模型 {prev_name} 以腾出空间")
                    self._unload_current_vram_locked(target_model=model_id)
                    if auto_load:
                        loader = self._loaders.get(model_id)
                        if loader is not None:
                            load_t0 = time.perf_counter()
                            self.set_stage("加载模型权重")
                            _emit_task("加载模型", f"正在加载 {spec_name} 至 GPU 显存（首次将自动缓存至本地 SSD 加速）")
                            logger.info("正在加载模型至显存: %s", model_id)
                            loader()
                            load_sec = round(time.perf_counter() - load_t0, 1)
                            _emit_task("加载完成", f"{spec_name} 已加载就绪（耗时 {load_sec}s）", status="ok")
                        self._resident_model = model_id
                        self._resident_since = time.time()
                        self._ram_models.pop(model_id, None)
                        self._invalidate_stats_cache()
                self.set_stage("模型推理中" if task_id else None)
                yield
                if not was_resident and not auto_load:
                    self._resident_model = model_id
                    self._resident_since = time.time()
                    self._ram_models.pop(model_id, None)
                    self._invalidate_stats_cache()
            finally:
                self._busy = False
                self._active_model = None
                self._active_stage = None
        finally:
            self._lock.release()

    def mark_resident(self, model_id: str) -> None:
        """在自定义加载路径完成后标记当前驻留显存模型。"""
        with self._lock:
            self._resident_model = model_id
            self._resident_since = time.time()

    def preload(self, model_id: str) -> Dict[str, Any]:
        """手动预热加载指定模型至 GPU 显存（锁内原子探针验收，彻底杜绝释放锁后被竞态卸载）。"""
        self._validate_model_id(model_id)
        self._ensure_disk_ready(model_id)

        t0 = time.perf_counter()
        with self._lock:
            with self.acquire(model_id, auto_load=True):
                pass
            # 在同一把锁内执行真实物理状态验收，杜绝锁释放瞬间被其他排队线程卸载导致的 TOCTOU 竞态
            probe_res = self.probe_model_state(model_id)
            if not probe_res["in_vram"] and not probe_res["in_ram"]:
                self._resident_model = None
                self._resident_since = None
                raise GatewayError(
                    code="preload_verify_failed",
                    message=f"模型 {model_id} 加载后探针校验未生效（当前状态: {probe_res['device_detail']}）",
                    status_code=500,
                )
            self._invalidate_stats_cache()
            elapsed = round(time.perf_counter() - t0, 2)
            return {
                "loaded_model": model_id,
                "resident_model": self._resident_model,
                "ram_models": self.ram_models,
                "device_detail": probe_res["device_detail"],
                "elapsed_sec": elapsed,
                "vram": self.get_gpu_stats(force=True),
                "ram": self.get_ram_stats(force=True),
            }

    def unload(
        self, model_id: Optional[str] = None, keep_in_ram: Optional[bool] = None
    ) -> Dict[str, Any]:
        """手动卸载指定模型的 GPU 显存，或释放全部 GPU 显存。"""
        with self._lock:
            if model_id is not None:
                self._validate_model_id(model_id)
                if self._resident_model != model_id:
                    # 非当前驻留显存模型，仅在非 RAM 常驻时清理一次兜底显存
                    if model_id not in self._ram_models:
                        unloader = self._unloaders.get(model_id)
                        if unloader is not None:
                            try:
                                unloader()
                            except Exception:
                                pass
                    free_cuda_memory()
                    return {
                        "unloaded_model": None,
                        "resident_model": self._resident_model,
                        "ram_models": self.ram_models,
                        "vram": self.get_gpu_stats(force=True),
                        "ram": self.get_ram_stats(force=True),
                    }
                unloaded = self._unload_current_vram_locked(
                    target_model=None, keep_in_ram=keep_in_ram
                )
                return {
                    "unloaded_model": unloaded,
                    "resident_model": self._resident_model,
                    "ram_models": self.ram_models,
                    "vram": self.get_gpu_stats(force=True),
                    "ram": self.get_ram_stats(force=True),
                }

            unloaded = self._unload_current_vram_locked(
                target_model=None, keep_in_ram=keep_in_ram
            )
            # 兜底清理所有未入驻 RAM 的卸载器，防止外部进程残留 CUDA 上下文
            for mid, fn in self._unloaders.items():
                if mid == unloaded or mid in self._ram_models:
                    continue
                try:
                    fn()
                except Exception:
                    pass
            free_cuda_memory()
            return {
                "unloaded_model": unloaded,
                "resident_model": self._resident_model,
                "ram_models": self.ram_models,
                "vram": self.get_gpu_stats(force=True),
                "ram": self.get_ram_stats(force=True),
            }

    def preload_ram(self, model_id: str) -> Dict[str, Any]:
        """
        将指定模型入驻系统内存（CPU RAM，0 GPU 显存占用）：
        - 若模型当前在 GPU 显存中，直接安全撤回至系统内存并腾出显存；
        - 若模型未加载，直接加载到系统内存待命。
        """
        self._validate_model_id(model_id)
        self._ensure_disk_ready(model_id)

        t0 = time.perf_counter()
        with self._lock:
            self._busy = True
            self._active_model = model_id
            self._active_stage = "入驻系统内存"
            try:
                ram_loader = self._ram_loaders.get(model_id)
                if ram_loader is not None:
                    logger.info("正在将模型入驻系统内存 (RAM): %s", model_id)
                    ram_loader()
                else:
                    loader = self._loaders.get(model_id)
                    if loader is not None:
                        loader()
                if self._resident_model == model_id:
                    self._resident_model = None
                    self._resident_since = None
                self._ram_models[model_id] = time.time()
                free_cuda_memory()
            finally:
                self._busy = False
                self._active_model = None
                self._active_stage = None

            # 在同一把锁内执行真实物理状态验收，杜绝并发竞态
            probe_res = self.probe_model_state(model_id)
            if not probe_res["in_ram"]:
                self._ram_models.pop(model_id, None)
                raise GatewayError(
                    code="ram_preload_verify_failed",
                    message=f"模型 {model_id} 入驻内存后探针校验未生效（当前状态: {probe_res['device_detail']}）",
                    status_code=500,
                )
            self._invalidate_stats_cache()
            elapsed = round(time.perf_counter() - t0, 2)
            return {
                "ram_loaded_model": model_id,
                "resident_model": self._resident_model,
                "ram_models": self.ram_models,
                "device_detail": probe_res["device_detail"],
                "elapsed_sec": elapsed,
                "vram": self.get_gpu_stats(force=True),
                "ram": self.get_ram_stats(force=True),
            }

    def unload_ram(self, model_id: Optional[str] = None) -> Dict[str, Any]:
        """
        彻底卸载指定模型或全部模型的系统内存（CPU RAM）占用并触发 glibc malloc_trim(0) 归还 OS。
        若目标模型同时驻留显存，也会安全撤出显存避免悬空状态。
        """
        with self._lock:
            released: List[str] = []
            if model_id is not None:
                self._validate_model_id(model_id)
                was_tracked = model_id in self._ram_models or self._resident_model == model_id
                if self._resident_model == model_id:
                    self._resident_model = None
                    self._resident_since = None
                self._ram_models.pop(model_id, None)

                ram_unloader = self._ram_unloaders.get(model_id) or self._unloaders.get(model_id)
                if ram_unloader is not None:
                    logger.info("正在从系统内存 (RAM) 彻底卸载模型: %s", model_id)
                    try:
                        ram_unloader()
                    except Exception as exc:
                        logger.warning("卸载模型内存 %s 时出现异常: %s", model_id, exc)
                if was_tracked:
                    released.append(model_id)
                free_cuda_memory()
                free_ram_memory()
                return {
                    "unloaded_ram_models": released,
                    "resident_model": self._resident_model,
                    "ram_models": self.ram_models,
                    "vram": self.get_gpu_stats(force=True),
                    "ram": self.get_ram_stats(force=True),
                }

            # 清空全部系统内存占用（含所有 RAM 常驻模型及所有后台模型对象/进程）
            targets = list(self._ram_models.keys())
            if self._resident_model and self._resident_model not in targets:
                targets.append(self._resident_model)

            self._ram_models.clear()
            self._resident_model = None
            self._resident_since = None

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
            return {
                "unloaded_ram_models": released,
                "resident_model": self._resident_model,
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
        """以非阻塞后台线程执行显存/内存装卸，10ms 返回，彻底避免代理超时与重复点击死锁。"""
        if model_id is not None:
            self._validate_model_id(model_id)
        if action in ("preload_vram", "preload_ram"):
            assert model_id is not None
            self._ensure_disk_ready(model_id)

        action_labels = {
            "preload_vram": "加载显存",
            "unload_vram": "卸载显存",
            "preload_ram": "入驻系统内存",
            "unload_ram": "卸载系统内存",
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
                active = self._active_model or "模型"
                raise GatewayError(
                    code="gpu_busy",
                    message=f"当前正在执行 {active} 推理或加载，请稍候再操作",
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
                            "message": f"{model_name} {label}失败",
                            "error": err_msg[:500],
                        }
                    )

        threading.Thread(target=_worker, daemon=True, name=f"res-{op_id}").start()
        return {
            "accepted": True,
            "resource_op": snapshot,
            "resident_model": self._resident_model,
            "ram_models": self.ram_models,
        }

    def get_gpu_stats(self, force: bool = False) -> Dict[str, Any]:
        """实时查询 GPU 型号、显存与算力利用率（优先走零显存开销的 nvidia-smi，带 1.5s 微缓存）。"""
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
        """实时查询本地工作区/临时盘可用空间（带 10s 轻量缓存，避免频繁 stat Google Drive FUSE）。"""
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
        """实时查询系统内存（CPU RAM）总量、已用与可用指标（带 1.5s 微缓存）。"""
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
        """返回用于健康检查与前端双层状态条的实时快照（自动执行六模型真实物理探针纠偏）。"""
        self.reconcile_all_states(force=force)
        gpu = self.get_gpu_stats(force=force)
        ram = self.get_ram_stats(force=force)
        disk = self.get_disk_stats(force=force)
        return {
            **gpu,
            **ram,
            **disk,
            "resident_model": self._resident_model,
            "resident_since": self._resident_since,
            "ram_models": self.ram_models,
            "busy": self._busy,
            "active_model": self._active_model,
            "busy_detail": self._active_stage,
            "resource_op": self.get_resource_op(),
            "subservices": self.get_subservices_status(),
        }


vram_manager = VRAMManager()

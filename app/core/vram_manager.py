"""线程安全/异步安全的全局双层资源调度器（GPU 显存 VRAM + 系统内存 CPU RAM 分开控制）。"""

from __future__ import annotations

import ctypes
import gc
import logging
import os
import platform
import re
import subprocess
import threading
import time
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
        self._loaders: Dict[str, Callable[[], None]] = {}
        self._unloaders: Dict[str, Callable[[], None]] = {}
        self._ram_loaders: Dict[str, Callable[[], None]] = {}
        self._ram_unloaders: Dict[str, Callable[[], None]] = {}

    def register_model(
        self,
        model_id: str,
        loader: Callable[[], None],
        unloader: Callable[[], None],
        ram_loader: Optional[Callable[[], None]] = None,
        ram_unloader: Optional[Callable[[], None]] = None,
    ) -> None:
        """注册模型的显存加载/卸载及系统内存入驻/卸载回调。"""
        with self._lock:
            self._loaders[model_id] = loader
            self._unloaders[model_id] = unloader
            if ram_loader is not None:
                self._ram_loaders[model_id] = ram_loader
            if ram_unloader is not None:
                self._ram_unloaders[model_id] = ram_unloader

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
    def acquire(self, model_id: str, auto_load: bool = True) -> Iterator[None]:
        """
        独占获取 GPU 执行权，并确保目标模型处于显存热驻留状态。
        切换模型前自动释放旧显存模型（若其已入驻 RAM 则自动撤回 RAM，否则彻底清理）。
        """
        self._validate_model_id(model_id)

        with self._lock:
            self._busy = True
            self._active_model = model_id
            was_resident = self._resident_model == model_id
            try:
                if not was_resident:
                    self._unload_current_vram_locked(target_model=model_id)
                    if auto_load:
                        loader = self._loaders.get(model_id)
                        if loader is not None:
                            logger.info("正在加载模型至显存: %s", model_id)
                            loader()
                        self._resident_model = model_id
                        self._resident_since = time.time()
                yield
                if not was_resident and not auto_load:
                    self._resident_model = model_id
                    self._resident_since = time.time()
            finally:
                self._busy = False
                self._active_model = None

    def mark_resident(self, model_id: str) -> None:
        """在自定义加载路径完成后标记当前驻留显存模型。"""
        with self._lock:
            self._resident_model = model_id
            self._resident_since = time.time()

    def preload(self, model_id: str) -> Dict[str, Any]:
        """手动预热加载指定模型至 GPU 显存。"""
        self._validate_model_id(model_id)
        self._ensure_disk_ready(model_id)

        t0 = time.perf_counter()
        with self.acquire(model_id, auto_load=True):
            pass
        elapsed = round(time.perf_counter() - t0, 2)
        return {
            "loaded_model": model_id,
            "resident_model": self._resident_model,
            "ram_models": self.ram_models,
            "elapsed_sec": elapsed,
            "vram": self.get_gpu_stats(),
            "ram": self.get_ram_stats(),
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
                        "vram": self.get_gpu_stats(),
                        "ram": self.get_ram_stats(),
                    }
                unloaded = self._unload_current_vram_locked(
                    target_model=None, keep_in_ram=keep_in_ram
                )
                return {
                    "unloaded_model": unloaded,
                    "resident_model": self._resident_model,
                    "ram_models": self.ram_models,
                    "vram": self.get_gpu_stats(),
                    "ram": self.get_ram_stats(),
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
                "vram": self.get_gpu_stats(),
                "ram": self.get_ram_stats(),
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

        elapsed = round(time.perf_counter() - t0, 2)
        return {
            "ram_loaded_model": model_id,
            "resident_model": self._resident_model,
            "ram_models": self.ram_models,
            "elapsed_sec": elapsed,
            "vram": self.get_gpu_stats(),
            "ram": self.get_ram_stats(),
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
                    "vram": self.get_gpu_stats(),
                    "ram": self.get_ram_stats(),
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
                "vram": self.get_gpu_stats(),
                "ram": self.get_ram_stats(),
            }

    def get_gpu_stats(self) -> Dict[str, Any]:
        """实时查询 GPU 型号与显存使用指标。"""
        torch = _try_import_torch()
        if torch is not None and torch.cuda.is_available():
            try:
                free_b, total_b = torch.cuda.mem_get_info()
                used_b = max(0, total_b - free_b)
                total_gb = round(total_b / (1024**3), 2)
                free_gb = round(free_b / (1024**3), 2)
                used_gb = round(used_b / (1024**3), 2)
                util_pct = round((used_b / total_b) * 100.0, 1) if total_b > 0 else 0.0
                return {
                    "cuda_available": True,
                    "gpu_name": torch.cuda.get_device_name(0),
                    "vram_used_gb": used_gb,
                    "vram_free_gb": free_gb,
                    "vram_total_gb": total_gb,
                    "vram_utilization_pct": util_pct,
                }
            except Exception as exc:
                logger.warning("读取 CUDA 显存信息失败: %s", exc)

        return {
            "cuda_available": False,
            "gpu_name": "CPU (No CUDA)",
            "vram_used_gb": 0.0,
            "vram_free_gb": 0.0,
            "vram_total_gb": 0.0,
            "vram_utilization_pct": 0.0,
        }

    def get_ram_stats(self) -> Dict[str, Any]:
        """实时查询系统内存（CPU RAM）总量、已用与可用指标。"""
        linux_stats = _read_linux_meminfo()
        if linux_stats is not None:
            return linux_stats
        try:
            import psutil  # type: ignore

            vm = psutil.virtual_memory()
            used_b = max(0, vm.total - vm.available)
            return {
                "ram_used_gb": round(used_b / (1024**3), 2),
                "ram_free_gb": round(vm.available / (1024**3), 2),
                "ram_total_gb": round(vm.total / (1024**3), 2),
                "ram_utilization_pct": round(float(vm.percent), 1),
            }
        except Exception:
            pass
        mac_stats = _read_macos_meminfo()
        if mac_stats is not None:
            return mac_stats
        return {
            "ram_used_gb": 0.0,
            "ram_free_gb": 0.0,
            "ram_total_gb": 0.0,
            "ram_utilization_pct": 0.0,
        }

    def get_status_snapshot(self) -> Dict[str, Any]:
        """返回用于健康检查与前端双层状态条的实时快照。"""
        gpu = self.get_gpu_stats()
        ram = self.get_ram_stats()
        return {
            **gpu,
            **ram,
            "resident_model": self._resident_model,
            "resident_since": self._resident_since,
            "ram_models": self.ram_models,
            "busy": self._busy,
            "active_model": self._active_model,
        }


vram_manager = VRAMManager()

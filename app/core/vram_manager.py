"""线程安全/异步安全的全局动态显存互斥调度器（VRAM Manager）。"""

from __future__ import annotations

import gc
import logging
import threading
import time
from contextlib import contextmanager
from typing import Any, Callable, Dict, Iterator, Optional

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


class VRAMManager:
    """
    单卡 22GB+ 显存互斥调度器。
    - 同一模型连续调用时保持热驻留（Hot-resident）秒级响应；
    - 切换至其它模型前自动调用已注册的卸载钩子并强制释放 CUDA 显存；
    - 提供线程安全的 `acquire(model_id)` 上下文、手动 `preload` / `unload` 与实时显存遥测。
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._resident_model: Optional[str] = None
        self._resident_since: Optional[float] = None
        self._busy: bool = False
        self._active_model: Optional[str] = None
        self._loaders: Dict[str, Callable[[], None]] = {}
        self._unloaders: Dict[str, Callable[[], None]] = {}

    def register_model(
        self,
        model_id: str,
        loader: Callable[[], None],
        unloader: Callable[[], None],
    ) -> None:
        """注册模型的加载与卸载回调。"""
        with self._lock:
            self._loaders[model_id] = loader
            self._unloaders[model_id] = unloader

    @property
    def resident_model(self) -> Optional[str]:
        return self._resident_model

    @property
    def is_busy(self) -> bool:
        return self._busy

    def _unload_current_locked(self, target_model: Optional[str] = None) -> Optional[str]:
        """在持有锁的情况下卸载当前驻留模型。"""
        current = self._resident_model
        if current is None:
            return None
        if target_model is not None and current == target_model:
            return None

        unloader = self._unloaders.get(current)
        logger.info("正在卸载当前驻留模型: %s -> 目标: %s", current, target_model or "none")
        if unloader is not None:
            try:
                unloader()
            except Exception as exc:
                logger.warning("卸载模型 %s 时出现异常: %s", current, exc)

        self._resident_model = None
        self._resident_since = None
        free_cuda_memory()
        return current

    @contextmanager
    def acquire(self, model_id: str, auto_load: bool = True) -> Iterator[None]:
        """
        独占获取 GPU 执行权，并确保目标模型处于热驻留状态。
        切换模型前自动卸载旧模型并回收显存。
        """
        if model_id not in settings.model_specs:
            raise GatewayError("invalid_model", f"未知模型标识: {model_id}", status_code=400)

        with self._lock:
            self._busy = True
            self._active_model = model_id
            was_resident = self._resident_model == model_id
            try:
                if not was_resident:
                    self._unload_current_locked(target_model=model_id)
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
        """在自定义加载路径完成后标记当前驻留模型。"""
        with self._lock:
            self._resident_model = model_id
            self._resident_since = time.time()

    def unload(self, model_id: Optional[str] = None) -> Dict[str, Any]:
        """手动卸载当前驻留模型或指定模型。"""
        with self._lock:
            if model_id is not None and model_id not in settings.model_specs:
                raise GatewayError("invalid_model", f"未知模型标识: {model_id}", status_code=400)
            if model_id is not None and self._resident_model != model_id:
                # 若指定模型未驻留，仍执行一次显存碎片清理确保安全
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
                    "vram": self.get_gpu_stats(),
                }

            unloaded = self._unload_current_locked(target_model=None)
            # 额外兜底调用所有未清理卸载器，避免外部常驻进程残留
            if model_id is None:
                for mid, fn in self._unloaders.items():
                    if mid != unloaded:
                        try:
                            fn()
                        except Exception:
                            pass
                free_cuda_memory()
            return {
                "unloaded_model": unloaded,
                "resident_model": self._resident_model,
                "vram": self.get_gpu_stats(),
            }

    def preload(self, model_id: str) -> Dict[str, Any]:
        """手动预热加载指定模型。"""
        if model_id not in settings.model_specs:
            raise GatewayError("invalid_model", f"未知模型标识: {model_id}", status_code=400)
        disk = settings.check_model_disk_status(model_id)
        if not disk["disk_ready"]:
            raise GatewayError(
                code="model_not_ready",
                message=f"模型权重未就绪: {model_id}",
                status_code=503,
                details=disk,
            )

        t0 = time.perf_counter()
        with self.acquire(model_id, auto_load=True):
            pass
        elapsed = round(time.perf_counter() - t0, 2)
        return {
            "loaded_model": model_id,
            "resident_model": self._resident_model,
            "elapsed_sec": elapsed,
            "vram": self.get_gpu_stats(),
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

    def get_status_snapshot(self) -> Dict[str, Any]:
        """返回用于健康检查与前端状态条的快照。"""
        gpu = self.get_gpu_stats()
        return {
            **gpu,
            "resident_model": self._resident_model,
            "resident_since": self._resident_since,
            "busy": self._busy,
            "active_model": self._active_model,
        }


vram_manager = VRAMManager()

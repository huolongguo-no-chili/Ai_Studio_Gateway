"""BS-RoFormer Viperx-1297 人声与伴奏分离服务（audio-separator[gpu]）。"""

from __future__ import annotations

import inspect
import logging
import shutil
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.auth import build_file_url
from app.config import settings
from app.core.media import cleanup_temp_files, resolve_media_source
from app.core.model_cache import disk_sync_manager
from app.core.task_manager import task_manager
from app.core.vram_manager import free_cuda_memory, free_ram_memory, vram_manager
from app.errors import GatewayError
from app.schemas.bs_roformer import BSRoFormerRequest

logger = logging.getLogger("gateway.service.bs_roformer")


class BSRoFormerService:
    """BS-RoFormer Viperx-1297 音轨分离与配置签名热复用服务。"""

    def __init__(self) -> None:
        self._separator: Any = None
        self._config_sig: Optional[Tuple[Any, ...]] = None
        self._device_mode: Optional[str] = None  # "vram" | "ram" | None
        vram_manager.register_model(
            model_id="bs_roformer",
            loader=self.preload,
            unloader=self.unload,
            ram_loader=self.load_to_ram,
            ram_unloader=self.unload,
            state_probe=self.probe_state,
        )

    def probe_state(self) -> Dict[str, Any]:
        """真实探测 BS-RoFormer 分离器对象与模型权重张量当前物理设备。"""
        if self._separator is None:
            self._device_mode = None
            return {"in_vram": False, "in_ram": False, "device_detail": "unloaded"}
        # 优先探测底层 PyTorch 权重张量的真实物理设备，杜绝假状态
        model_inst = getattr(self._separator, "model_instance", None)
        inner = getattr(model_inst, "model_run", None) or getattr(model_inst, "model", None)
        if inner is not None and hasattr(inner, "parameters"):
            try:
                dev_type = next(inner.parameters()).device.type
                if dev_type == "cuda":
                    self._device_mode = "vram"
                    return {"in_vram": True, "in_ram": False, "device_detail": "cuda:0"}
                self._device_mode = "ram"
                return {"in_vram": False, "in_ram": True, "device_detail": "cpu:ram"}
            except Exception:
                pass
        if self._device_mode == "vram":
            return {"in_vram": True, "in_ram": False, "device_detail": "cuda:0"}
        if self._device_mode == "ram":
            return {"in_vram": False, "in_ram": True, "device_detail": "cpu:ram"}
        return {"in_vram": False, "in_ram": False, "device_detail": "unloaded"}

    def _build_separator(
        self,
        sig: Tuple[Any, ...],
        work_dir: str,
        req: Optional[BSRoFormerRequest],
        force_cpu: bool = False,
    ) -> Any:
        disk = settings.check_model_disk_status("bs_roformer")
        if not disk["disk_ready"]:
            raise GatewayError(
                code="model_not_ready",
                message="BS-RoFormer Viperx-1297 模型权重未就绪",
                status_code=503,
                details=disk,
            )

        import torch
        from audio_separator.separator import Separator

        if self._separator is not None and self._config_sig == sig:
            self._separator.output_dir = work_dir
            model_inst = getattr(self._separator, "model_instance", None)
            if model_inst is not None and hasattr(model_inst, "output_dir"):
                model_inst.output_dir = work_dir
            return self._separator

        self.unload()
        free_cuda_memory()
        has_cuda = bool(torch.cuda.is_available() and not force_cpu)
        local_sep_dir = disk_sync_manager.resolve_local_model_dir("bs_roformer")
        vram_manager.set_stage("从本地磁盘加载 BS-RoFormer 权重", progress_pct=35.0)

        if req is None:
            raw_kwargs: Dict[str, Any] = {
                "model_file_dir": str(local_sep_dir),
                "output_dir": work_dir,
                "output_format": "WAV",
                "sample_rate": 44100,
                "normalization_threshold": 0.9,
                "amplification_threshold": 0.0,
                "invert_using_spec": False,
                "use_autocast": has_cuda,
                "use_soundfile": False,
                "use_cpu": force_cpu,
                "mdxc_params": {
                    "segment_size": 256,
                    "override_model_segment_size": False,
                    "batch_size": 1,
                    "overlap": 8,
                    "pitch_shift": 0,
                },
            }
        else:
            bitrate = req.bitrate if req.output_format in ("mp3", "m4a") else None
            raw_kwargs = {
                "model_file_dir": str(local_sep_dir),
                "output_dir": work_dir,
                "output_format": req.output_format.upper(),
                "output_bitrate": bitrate,
                "sample_rate": req.sample_rate,
                "output_single_stem": req.output_single_stem,
                "normalization_threshold": req.normalization_threshold,
                "amplification_threshold": req.amplification_threshold,
                "invert_using_spec": req.invert_using_spec,
                "use_autocast": bool(req.use_autocast and has_cuda),
                "use_soundfile": bool(req.use_soundfile),
                "use_cpu": force_cpu,
                "mdxc_params": req.mdxc_params.model_dump(),
            }

        # 动态对齐当前安装的 audio-separator 版本签名，免疫小版本差异
        try:
            valid_params = set(inspect.signature(Separator.__init__).parameters.keys())
            sep_kwargs = {k: v for k, v in raw_kwargs.items() if k in valid_params}
        except (TypeError, ValueError):
            sep_kwargs = raw_kwargs
        sep = Separator(**sep_kwargs)

        sep.load_model(model_filename=settings.bs_roformer_ckpt)
        self._separator = sep
        self._config_sig = sig
        self._device_mode = "ram" if (force_cpu or not torch.cuda.is_available()) else "vram"
        return sep

    def _move_separator_device(self, target_dev: str) -> bool:
        """原地迁移 BS-RoFormer 底层 PyTorch 模型设备（RAM ↔ VRAM 秒切，避免重读盘）。"""
        import torch

        if self._separator is None:
            return False
        model_inst = getattr(self._separator, "model_instance", None)
        inner = getattr(model_inst, "model_run", None) or getattr(model_inst, "model", None)
        if inner is None or not hasattr(inner, "to"):
            return False
        try:
            dev_obj = torch.device(target_dev)
            inner.to(dev_obj)
            if model_inst is not None and hasattr(model_inst, "torch_device"):
                model_inst.torch_device = dev_obj
            if hasattr(self._separator, "torch_device"):
                self._separator.torch_device = dev_obj
            return True
        except Exception as exc:
            logger.warning("BS-RoFormer 原地迁至 %s 失败: %s", target_dev, exc)
            return False

    def preload(self) -> None:
        """从系统内存将 BS-RoFormer 原地迁入 GPU 显存（不重复读盘，并同步对齐默认推理签名）。"""
        import torch

        if self._separator is None:
            raise GatewayError(
                code="ram_required",
                message="BS-RoFormer Viperx-1297 尚未入驻系统内存，请先点击「入驻内存」",
                status_code=409,
            )
        if torch.cuda.is_available():
            vram_manager.set_stage("从系统内存迁入 GPU 显存", progress_pct=45.0)
            if self._move_separator_device("cuda:0"):
                # 同步开启 CUDA 混合精度并对齐默认 14 元组签名，确保首次推理 100% 命中热复用免重载
                if hasattr(self._separator, "use_autocast"):
                    self._separator.use_autocast = True
                model_inst = getattr(self._separator, "model_instance", None)
                if model_inst is not None and hasattr(model_inst, "use_autocast"):
                    model_inst.use_autocast = True
                self._config_sig = (
                    "wav", None, 44100, None, 0.9, 0.0, False, True, False, 256, False, 8, 1, 0
                )
                self._device_mode = "vram"
                vram_manager.set_stage("BS-RoFormer 显存就绪", progress_pct=96.0)
                logger.info("BS-RoFormer 已从系统内存原地秒迁至 GPU 显存")
                return
            # 兜底：若该版本 audio-separator 不支持原地迁移，从本地 SSD 快速构建到 CUDA
            settings.ensure_runtime_dirs()
            default_sig = ("wav", None, 44100, None, 0.9, 0.0, False, True, False, 256, False, 8, 1, 0)
            self._build_separator(default_sig, str(settings.output_dir), None, force_cpu=False)
            vram_manager.set_stage("BS-RoFormer 显存就绪", progress_pct=96.0)
            logger.info("BS-RoFormer Viperx-1297 显存加载完成 (%s)", self._device_mode)
            return
        self._device_mode = "vram"

    def load_to_ram(self) -> None:
        """将 BS-RoFormer 从本地高速磁盘纯 CPU 加载（或从显存原地退回）至系统内存。"""
        settings.ensure_runtime_dirs()
        if self._separator is not None:
            vram_manager.set_stage("将 BS-RoFormer 从显存退回内存", progress_pct=45.0)
            self._move_separator_device("cpu")
            if hasattr(self._separator, "use_autocast"):
                self._separator.use_autocast = False
            model_inst = getattr(self._separator, "model_instance", None)
            if model_inst is not None and hasattr(model_inst, "use_autocast"):
                model_inst.use_autocast = False
            self._device_mode = "ram"
            free_cuda_memory()
            vram_manager.set_stage("BS-RoFormer 已退回系统内存", progress_pct=96.0)
            logger.info("BS-RoFormer 已原地退回系统内存 (RAM)，GPU 显存已清空")
            return
        ram_sig = ("wav", None, 44100, None, 0.9, 0.0, False, False, False, 256, False, 8, 1, 0)
        self._build_separator(ram_sig, str(settings.output_dir), None, force_cpu=True)
        self._move_separator_device("cpu")
        self._device_mode = "ram"
        free_cuda_memory()
        vram_manager.set_stage("BS-RoFormer 内存就绪", progress_pct=96.0)
        logger.info("BS-RoFormer 已从本地 SSD 常驻系统内存 (RAM)")

    def unload(self) -> None:
        self._separator = None
        self._config_sig = None
        self._device_mode = None
        free_cuda_memory()
        free_ram_memory()

    @staticmethod
    def _detect_stem_name(filename: str) -> str:
        low = filename.lower()
        if "vocal" in low:
            return "Vocals"
        if "instrument" in low or "no_vocal" in low or "other" in low:
            return "Instrumental"
        return Path(filename).stem

    def separate(
        self,
        task_id: str,
        req: BSRoFormerRequest,
        base_url: str,
        uploaded_file: Optional[str] = None,
    ) -> Dict[str, Any]:
        """执行人声与伴奏分离，并返回各音轨产物访问地址。"""
        t0 = time.perf_counter()
        temp_files: List[Optional[str]] = [uploaded_file]
        work_dir = settings.tmp_dir / f"sep_{task_id}"
        try:
            audio_path = uploaded_file
            if audio_path is None:
                audio_ref = req.resolve_audio_ref()
                if not audio_ref:
                    raise GatewayError(
                        code="missing_audio",
                        message="请上传音视频文件或提供 audio / audio_url / audio_base64",
                        status_code=400,
                    )
                audio_path = resolve_media_source(audio_ref, ".wav")
                temp_files.append(audio_path)

            settings.ensure_runtime_dirs()
            work_dir.mkdir(parents=True, exist_ok=True)

            bitrate = req.bitrate if req.output_format in ("mp3", "m4a") else None
            sig = (
                req.output_format,
                bitrate,
                req.sample_rate,
                req.output_single_stem,
                req.normalization_threshold,
                req.amplification_threshold,
                req.invert_using_spec,
                req.use_autocast,
                req.use_soundfile,
                req.mdxc_params.segment_size,
                req.mdxc_params.override_model_segment_size,
                req.mdxc_params.overlap,
                req.mdxc_params.batch_size,
                req.mdxc_params.pitch_shift,
            )

            with vram_manager.acquire("bs_roformer", auto_load=False, task_id=task_id):
                task_manager.check_cancelled(task_id)
                task_manager.add_event(
                    task_id,
                    "模型分离",
                    f"复用显存中的 BS-RoFormer（格式={req.output_format.upper()} · {req.sample_rate}Hz · overlap={req.mdxc_params.overlap}）",
                )
                sep = self._build_separator(sig, str(work_dir), req)
                vram_manager.set_stage("音轨分离推理中", progress_pct=50.0)
                raw_outputs = sep.separate(audio_path)
                task_manager.check_cancelled(task_id)

            stems_out: List[Dict[str, Any]] = []
            for idx, out_item in enumerate(raw_outputs):
                src_p = Path(out_item)
                if not src_p.is_absolute():
                    src_p = work_dir / src_p
                if not src_p.exists():
                    continue
                stem_label = self._detect_stem_name(src_p.name)
                ext = src_p.suffix.lower().lstrip(".") or req.output_format
                safe_stem = stem_label.lower().replace(" ", "_")
                final_name = f"roformer_{task_id}_{safe_stem}_{idx}.{ext}"
                shutil.move(str(src_p), str(settings.output_dir / final_name))
                stems_out.append(
                    {
                        "stem": stem_label,
                        "filename": final_name,
                        "url": build_file_url(base_url, final_name),
                        "format": ext,
                    }
                )

            if not stems_out:
                raise GatewayError(
                    code="separation_empty_output",
                    message="BS-RoFormer 执行完成但未产出任何音轨文件",
                    status_code=500,
                )

            elapsed = round(time.perf_counter() - t0, 2)
            return {
                "model": "bs_roformer",
                "output_format": req.output_format,
                "sample_rate": req.sample_rate,
                "stems": stems_out,
                "elapsed_sec": elapsed,
            }
        finally:
            cleanup_temp_files(temp_files)
            shutil.rmtree(work_dir, ignore_errors=True)


bs_roformer_service = BSRoFormerService()

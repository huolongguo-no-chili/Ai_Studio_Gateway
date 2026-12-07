"""BS-RoFormer Viperx-1297 人声与伴奏分离服务（audio-separator[gpu]）。"""

from __future__ import annotations

import inspect
import logging
import shutil
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.auth import build_file_url
from app.config import settings
from app.core.media import cleanup_temp_files, resolve_media_source
from app.core.residency import inspect_components, materialize_cpu_weights
from app.core.engine_process import run_media_command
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
        vram_manager.register_model(
            model_id="bs_roformer",
            loader=self.preload,
            unloader=self.unload,
            ram_loader=self.load_to_ram,
            ram_unloader=self.unload,
            state_probe=self.probe_state,
        )

    def probe_state(self) -> Dict[str, Any]:
        if self._separator is None:
            return inspect_components({})
        return inspect_components({"roformer": self._separator.model_instance.model_run})

    def preload(self):
        if self._separator is None:
            raise GatewayError("ram_required", "请先将 BS-RoFormer 入驻内存", status_code=409)
        self._move("cuda:0")

    def _move(self, device):
        import torch

        target = torch.device(device)
        sep = self._separator
        sep.model_instance.model_run.to(target)
        sep.model_instance.torch_device = sep.torch_device = target

    def load_to_ram(self):
        import torch
        from audio_separator.separator import Separator

        if self._separator is not None:
            self._move("cpu")
            return
        if not vram_manager.allow_cold_ram:
            raise GatewayError("residency_lost", "原模型实例已丢失，请手动重新入驻内存", status_code=409)
        folder = disk_sync_manager.resolve_local_model_dir("bs_roformer")

        class LocalCPUSeparator(Separator):
            def setup_accelerated_inferencing_device(self):
                self.torch_device = self.torch_device_cpu = torch.device("cpu")
                self.onnx_execution_provider = ["CPUExecutionProvider"]

            def download_model_files(self, model_filename):
                return (
                    model_filename,
                    "MDXC",
                    "BS-RoFormer",
                    str(folder / model_filename),
                    str(folder / settings.bs_roformer_yaml),
                )

        options = dict(
            model_file_dir=str(folder),
            output_dir=str(settings.tmp_dir),
            output_format="WAV",
            use_autocast=False,
        )
        valid = inspect.signature(Separator.__init__).parameters
        sep = LocalCPUSeparator(**{k: v for k, v in options.items() if k in valid})
        if sep.torch_device.type != "cpu":
            raise RuntimeError("分离器未确认纯 CPU 构造")
        try:
            sep.load_model(model_filename=settings.bs_roformer_ckpt)
        except SystemExit as exc:
            raise RuntimeError("audio-separator 无法读取本地权重，请核查版本与模型") from exc
        materialize_cpu_weights({"roformer": sep.model_instance.model_run})
        self._separator = sep

    def _separate(self, req, work_dir, audio_path, task_id):
        sep = self._separator
        engine = sep.model_instance
        config = {
            k: getattr(req, k)
            for k in (
                "normalization_threshold",
                "amplification_threshold",
                "invert_using_spec",
                "output_single_stem",
                "use_autocast",
            )
        }
        config.update(
            output_dir=str(work_dir),
            output_format="WAV",
            use_soundfile=req.use_soundfile,
            sample_rate=int(engine.model_data_cfgdict.audio.sample_rate),
        )
        for obj in (sep, engine):
            for k, v in config.items():
                setattr(obj, k, v)
        for k, v in req.mdxc_params.model_dump().items():
            setattr(engine, k, v)
        windows = 0

        def checkpoint(*args):
            nonlocal windows
            task_manager.check_cancelled(task_id)
            windows += 1
            vram_manager.set_stage(f"分离音频窗口 {windows}")

        hook = engine.model_run.register_forward_pre_hook(checkpoint)
        try:
            names = {stem: str(Path(work_dir).resolve() / stem) for stem in ("Vocals", "Instrumental")}
            if req.use_soundfile:
                import soundfile

                original = engine.__dict__.get("write_audio_soundfile")

                def write_pcm(path, samples):
                    task_manager.check_cancelled(task_id)
                    soundfile.write(path, samples, engine.sample_rate, subtype="PCM_24")

                engine.write_audio_soundfile = write_pcm
                try:
                    return sep.separate(audio_path, custom_output_names=names)
                finally:
                    if original is None:
                        del engine.write_audio_soundfile
                    else:
                        engine.write_audio_soundfile = original
            return sep.separate(audio_path, custom_output_names=names)
        finally:
            hook.remove()
            engine.clear_file_specific_paths()

    def unload(self) -> None:
        self._separator = None
        free_cuda_memory()
        free_ram_memory()

    @staticmethod
    def _detect_stem_name(filename: str) -> str:
        low = filename.lower()
        if "instrument" in low or "no_vocal" in low or "other" in low:
            return "Instrumental"
        if "vocal" in low:
            return "Vocals"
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
        work_dir = task_manager.output_dir(task_id) / "separation"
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
                audio_path = resolve_media_source(audio_ref, ".wav", task_id)
                temp_files.append(audio_path)

            settings.ensure_runtime_dirs()
            work_dir.mkdir(parents=True, exist_ok=True)

            with vram_manager.acquire("bs_roformer", auto_load=False, task_id=task_id):
                task_manager.check_cancelled(task_id)
                task_manager.add_event(
                    task_id,
                    "模型分离",
                    f"复用显存中的 BS-RoFormer（格式={req.output_format.upper()} · {req.sample_rate}Hz · overlap={req.mdxc_params.overlap}）",
                )
                raw_outputs = self._separate(req, work_dir, audio_path, task_id)
                task_manager.check_cancelled(task_id)

            stems_out: List[Dict[str, Any]] = []
            for idx, out_item in enumerate(raw_outputs):
                src_p = Path(out_item)
                if not src_p.is_absolute():
                    src_p = work_dir / src_p
                if not src_p.exists():
                    continue
                stem_label = self._detect_stem_name(src_p.name)
                ext = req.output_format
                safe_stem = stem_label.lower().replace(" ", "_")
                final_name = f"roformer_{task_id}_{safe_stem}_{idx}.{ext}"
                destination = task_manager.output_dir(task_id) / final_name
                vram_manager.set_stage(f"封装 {stem_label} · {ext.upper()}")
                cmd = [
                    "ffmpeg",
                    "-nostdin",
                    "-loglevel",
                    "error",
                    "-y",
                    "-i",
                    str(src_p),
                    "-ar",
                    str(req.sample_rate),
                ]
                if req.bitrate and ext in ("mp3", "m4a"):
                    cmd += ["-b:a", req.bitrate]
                run_media_command(cmd + [str(destination)], task_id, 300)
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

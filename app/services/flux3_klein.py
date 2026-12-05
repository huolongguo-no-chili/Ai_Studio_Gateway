"""black-forest-labs/flux-3-image-klein 生图与多图编辑服务。"""

from __future__ import annotations

import json
import logging
import time
from typing import Any, Dict, List, Optional

from PIL import Image

from app.auth import build_file_url
from app.config import settings
from app.core.media import cleanup_temp_files, resolve_media_source
from app.core.vram_manager import free_cuda_memory, free_ram_memory, vram_manager
from app.errors import GatewayError
from app.schemas.flux3_klein import Flux3KleinRequest

logger = logging.getLogger("gateway.service.flux3_klein")


class Flux3KleinService:
    """
    FLUX.3 Image Klein 单文件 DiT/VAE 加载与 ModularPipeline 调度器。
    严格移除 prompt_upsampler 子模块并启用 ComponentsManager.enable_auto_cpu_offload 以适配 22GB L4。
    """

    def __init__(self) -> None:
        self._pipe: Any = None
        self._manager: Any = None
        self._gpu_enabled: bool = False
        vram_manager.register_model(
            model_id="flux3_klein",
            loader=self.load,
            unloader=self.unload,
            ram_loader=self.load_to_ram,
            ram_unloader=self.unload,
        )

    def _build_pipeline(self, enable_cuda_offload: bool) -> None:
        disk = settings.check_model_disk_status("flux3_klein")
        if not disk["disk_ready"]:
            raise GatewayError(
                code="model_not_ready",
                message="FLUX.3 Image Klein 模型权重未就绪",
                status_code=503,
                details=disk,
            )

        import safetensors.torch
        import torch
        from diffusers import (
            AutoencoderKLFlux2,
            ComponentsManager,
            Flux3Transformer2DModel,
        )
        from diffusers.modular_pipelines import Flux3DistilledAutoBlocks

        try:
            flux_dir = str(settings.flux3_klein_dir)
            transformer = Flux3Transformer2DModel.from_single_file(
                f"{flux_dir}/model.safetensors",
                config=flux_dir,
                subfolder="transformer",
                torch_dtype=torch.bfloat16,
            )

            try:
                vae = AutoencoderKLFlux2.from_single_file(
                    f"{flux_dir}/ae.safetensors",
                    config=flux_dir,
                    subfolder="vae",
                    torch_dtype=torch.float32,
                )
            except Exception:
                from diffusers.loaders.single_file_utils import (
                    convert_flux2_vae_checkpoint_to_diffusers,
                )

                vae = AutoencoderKLFlux2.from_config(f"{flux_dir}/vae/config.json")
                sd = safetensors.torch.load_file(f"{flux_dir}/ae.safetensors")
                try:
                    sd = convert_flux2_vae_checkpoint_to_diffusers(sd, vae.config)
                except TypeError:
                    sd = convert_flux2_vae_checkpoint_to_diffusers(sd)
                vae.load_state_dict(sd, strict=False)
                vae.to(torch.float32).eval()

            blocks = Flux3DistilledAutoBlocks()
            if "prompt_upsampler" in blocks.sub_blocks:
                blocks.sub_blocks.pop("prompt_upsampler")

            mgr = ComponentsManager()
            use_cuda = bool(enable_cuda_offload and torch.cuda.is_available())
            if use_cuda:
                mgr.enable_auto_cpu_offload(device="cuda")

            pipe = blocks.init_pipeline(flux_dir, components_manager=mgr)
            pipe.load_components(
                names=["text_encoder", "tokenizer"], dtype={"default": torch.bfloat16}
            )
            pipe.update_components(transformer=transformer, vae=vae)

            self._pipe = pipe
            self._manager = mgr
            self._gpu_enabled = use_cuda
            logger.info(
                "FLUX.3 Image Klein 加载完成 (%s)",
                "GPU auto_cpu_offload" if use_cuda else "CPU RAM 常驻",
            )
        except Exception:
            self.unload()
            raise

    def load(self) -> None:
        """加载 FLUX.3 Klein 至 GPU 显存调度就绪态（若已在 RAM 则直接复用免重读云盘）。"""
        import torch

        if self._pipe is not None:
            if not self._gpu_enabled and torch.cuda.is_available() and self._manager is not None:
                self._manager.enable_auto_cpu_offload(device="cuda")
                self._gpu_enabled = True
                logger.info("FLUX.3 Image Klein 已从系统内存激活 GPU 显存调度")
            return
        self._build_pipeline(enable_cuda_offload=True)

    def load_to_ram(self) -> None:
        """将 FLUX.3 Klein 加载（或从 GPU 撤回）至系统内存 CPU RAM，释放全部 GPU 显存。"""
        if self._pipe is not None:
            # 将任意仍在 CUDA 上的子组件安全迁回 CPU RAM
            for attr in ("transformer", "vae", "text_encoder"):
                comp = getattr(self._pipe, attr, None)
                if comp is not None and hasattr(comp, "to"):
                    try:
                        comp.to("cpu")
                    except Exception:
                        pass
            self._gpu_enabled = False
            free_cuda_memory()
            logger.info("FLUX.3 Image Klein 已撤回至系统内存 (RAM)，GPU 显存已清空")
            return
        self._build_pipeline(enable_cuda_offload=False)

    def unload(self) -> None:
        """彻底释放 FLUX.3 Pipeline、GPU 显存与 15~22GB 系统内存。"""
        if self._manager is not None:
            try:
                if hasattr(self._manager, "remove_all"):
                    self._manager.remove_all()
            except Exception:
                pass
        self._pipe = None
        self._manager = None
        self._gpu_enabled = False
        free_cuda_memory()
        free_ram_memory()

    @staticmethod
    def build_effective_prompt(req: Flux3KleinRequest) -> str:
        """按 FLUX.3 官方规范将结构化 layout_boxes 拼接至 prompt 末尾。"""
        base_prompt = req.prompt.strip()
        if not req.layout_boxes:
            return base_prompt
        boxes_json = json.dumps(
            [box.to_prompt_dict() for box in req.layout_boxes],
            ensure_ascii=False,
        )
        return f"{base_prompt} {boxes_json}"

    @staticmethod
    def _save_image(img: Image.Image, dst_path: str, fmt: str, quality: int) -> None:
        if fmt == "jpeg":
            img.convert("RGB").save(dst_path, format="JPEG", quality=quality, optimize=True)
        elif fmt == "webp":
            img.convert("RGB").save(dst_path, format="WEBP", quality=quality)
        else:
            compress_level = max(0, min(9, round((100 - quality) * 9 / 99)))
            img.save(dst_path, format="PNG", compress_level=compress_level)

    def generate(
        self,
        task_id: str,
        req: Flux3KleinRequest,
        base_url: str,
        uploaded_ref_files: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """执行文生图或多参考图编辑（最多 10 张参考图）。"""
        import torch

        t0 = time.perf_counter()
        temp_files: List[Optional[str]] = list(uploaded_ref_files or [])
        ref_paths: List[str] = list(uploaded_ref_files or [])

        try:
            for src in req.reference_images:
                resolved = resolve_media_source(src, ".png")
                temp_files.append(resolved)
                ref_paths.append(resolved)

            if len(ref_paths) > 10:
                raise GatewayError(
                    code="too_many_references",
                    message="FLUX.3 Image Klein 最多支持 10 张参考图（<ref_image_0>..<ref_image_9>）",
                    status_code=400,
                )

            ref_pil_images: List[Image.Image] = []
            for p in ref_paths:
                with Image.open(p) as im:
                    ref_pil_images.append(im.convert("RGB").copy())

            width = req.resolved_width()
            height = req.resolved_height()
            effective_prompt = self.build_effective_prompt(req)
            base_seed = req.seed if req.seed is not None else int(time.time() * 1000) % (2**31)

            settings.ensure_runtime_dirs()
            ext = "jpg" if req.output_format == "jpeg" else req.output_format
            images_out: List[Dict[str, Any]] = []

            with vram_manager.acquire("flux3_klein", auto_load=True):
                pipe = self._pipe
                for idx in range(req.num_images):
                    cur_seed = (base_seed + idx) % (2**31)
                    kwargs: Dict[str, Any] = {
                        "prompt": effective_prompt,
                        "width": width,
                        "height": height,
                        "num_inference_steps": req.num_inference_steps,
                        "generator": torch.Generator("cpu").manual_seed(cur_seed),
                        "output": "images",
                    }
                    if req.max_sequence_length != 512:
                        kwargs["max_sequence_length"] = req.max_sequence_length
                    if ref_pil_images:
                        kwargs["image"] = ref_pil_images

                    try:
                        out = pipe(**kwargs)
                    except TypeError:
                        kwargs.pop("max_sequence_length", None)
                        out = pipe(**kwargs)
                    if isinstance(out, list):
                        img = out[0]
                    elif isinstance(out, dict):
                        img = out["images"][0]
                    elif hasattr(out, "images"):
                        img = out.images[0]
                    else:
                        img = out[0]
                    suffix = f"_{idx}" if req.num_images > 1 else ""
                    fname = f"flux3_{task_id}{suffix}.{ext}"
                    dst_path = str(settings.output_dir / fname)
                    self._save_image(img, dst_path, req.output_format, req.output_quality)
                    images_out.append(
                        {
                            "index": idx,
                            "filename": fname,
                            "url": build_file_url(base_url, fname),
                            "seed": cur_seed,
                            "width": img.width,
                            "height": img.height,
                            "format": req.output_format,
                        }
                    )

            elapsed = round(time.perf_counter() - t0, 2)
            return {
                "model": "flux3_klein",
                "effective_prompt": effective_prompt,
                "num_inference_steps": req.num_inference_steps,
                "reference_count": len(ref_pil_images),
                "images": images_out,
                "elapsed_sec": elapsed,
            }
        finally:
            cleanup_temp_files(temp_files)


flux3_klein_service = Flux3KleinService()

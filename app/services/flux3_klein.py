"""black-forest-labs/flux-3-image-klein 生图与多图编辑服务。"""

from __future__ import annotations

import json
import logging
from pathlib import Path
import time
from typing import Any, Dict, List, Optional

from PIL import Image

from app.auth import build_file_url
from app.core.residency import inspect_components, managed_state, materialize_cpu_weights
from app.config import settings
from app.core.media import cleanup_temp_files, resolve_media_source
from app.core.model_cache import disk_sync_manager
from app.core.task_manager import task_manager
from app.core.vram_manager import free_cuda_memory, free_ram_memory, vram_manager
from app.errors import GatewayError
from app.schemas.flux3_klein import Flux3KleinRequest

logger = logging.getLogger("gateway.service.flux3_klein")

# 参考 Hugging Face diffusers scripts/convert_flux2_to_diffusers.py (Apache-2.0)
_DIFFUSERS_VAE_TO_FLUX2_MAP: Dict[str, str] = {
    "encoder.conv_in.weight": "encoder.conv_in.weight",
    "encoder.conv_in.bias": "encoder.conv_in.bias",
    "encoder.conv_out.weight": "encoder.conv_out.weight",
    "encoder.conv_out.bias": "encoder.conv_out.bias",
    "encoder.conv_norm_out.weight": "encoder.norm_out.weight",
    "encoder.conv_norm_out.bias": "encoder.norm_out.bias",
    "decoder.conv_in.weight": "decoder.conv_in.weight",
    "decoder.conv_in.bias": "decoder.conv_in.bias",
    "decoder.conv_out.weight": "decoder.conv_out.weight",
    "decoder.conv_out.bias": "decoder.conv_out.bias",
    "decoder.conv_norm_out.weight": "decoder.norm_out.weight",
    "decoder.conv_norm_out.bias": "decoder.norm_out.bias",
    "quant_conv.weight": "encoder.quant_conv.weight",
    "quant_conv.bias": "encoder.quant_conv.bias",
    "post_quant_conv.weight": "decoder.post_quant_conv.weight",
    "post_quant_conv.bias": "decoder.post_quant_conv.bias",
    "bn.running_mean": "bn.running_mean",
    "bn.running_var": "bn.running_var",
}


def convert_flux2_vae_state_dict(vae_state_dict: Dict[str, Any], config: Any) -> Dict[str, Any]:
    """将 Black Forest Labs 原始 ae.safetensors 权重字典转换为 Diffusers AutoencoderKLFlux2 格式。"""
    # 若权重本身已是 Diffusers 键名格式，直接返回
    if any(k.startswith("encoder.down_blocks.") for k in vae_state_dict):
        return vae_state_dict

    def _cfg_get(key: str, default: Any) -> Any:
        if isinstance(config, dict):
            return config.get(key, default)
        return getattr(config, key, default)

    new_ckpt: Dict[str, Any] = {}
    for diff_key, ldm_key in _DIFFUSERS_VAE_TO_FLUX2_MAP.items():
        if ldm_key in vae_state_dict:
            new_ckpt[diff_key] = vae_state_dict[ldm_key]
        elif diff_key in vae_state_dict:
            new_ckpt[diff_key] = vae_state_dict[diff_key]

    def _update_resnet(keys: List[str], old_p: str, new_p: str) -> None:
        for k in keys:
            dk = k.replace(old_p, new_p).replace("nin_shortcut", "conv_shortcut")
            new_ckpt[dk] = vae_state_dict[k]

    def _update_attn(keys: List[str], old_p: str, new_p: str) -> None:
        for k in keys:
            dk = (
                k.replace(old_p, new_p)
                .replace("norm.weight", "group_norm.weight")
                .replace("norm.bias", "group_norm.bias")
                .replace("q.weight", "to_q.weight")
                .replace("q.bias", "to_q.bias")
                .replace("k.weight", "to_k.weight")
                .replace("k.bias", "to_k.bias")
                .replace("v.weight", "to_v.weight")
                .replace("v.bias", "to_v.bias")
                .replace("proj_out.weight", "to_out.0.weight")
                .replace("proj_out.bias", "to_out.0.bias")
            )
            tensor = vae_state_dict[k]
            if hasattr(tensor, "shape"):
                if len(tensor.shape) == 3:
                    tensor = tensor[:, :, 0]
                elif len(tensor.shape) == 4:
                    tensor = tensor[:, :, 0, 0]
            new_ckpt[dk] = tensor

    num_down = len(_cfg_get("down_block_types", [None, None, None, None]))
    for i in range(num_down):
        resnets = [k for k in vae_state_dict if f"down.{i}" in k and f"down.{i}.downsample" not in k]
        _update_resnet(resnets, f"down.{i}.block", f"down_blocks.{i}.resnets")
        if f"encoder.down.{i}.downsample.conv.weight" in vae_state_dict:
            new_ckpt[f"encoder.down_blocks.{i}.downsamplers.0.conv.weight"] = vae_state_dict[
                f"encoder.down.{i}.downsample.conv.weight"
            ]
            new_ckpt[f"encoder.down_blocks.{i}.downsamplers.0.conv.bias"] = vae_state_dict[
                f"encoder.down.{i}.downsample.conv.bias"
            ]

    for i in (1, 2):
        resnets = [k for k in vae_state_dict if f"encoder.mid.block_{i}" in k]
        _update_resnet(resnets, f"mid.block_{i}", f"mid_block.resnets.{i - 1}")

    enc_mid_attn = [k for k in vae_state_dict if "encoder.mid.attn" in k]
    _update_attn(enc_mid_attn, "mid.attn_1", "mid_block.attentions.0")

    num_up = len(_cfg_get("up_block_types", [None, None, None, None]))
    for i in range(num_up):
        block_id = num_up - 1 - i
        resnets = [k for k in vae_state_dict if f"up.{block_id}" in k and f"up.{block_id}.upsample" not in k]
        _update_resnet(resnets, f"up.{block_id}.block", f"up_blocks.{i}.resnets")
        if f"decoder.up.{block_id}.upsample.conv.weight" in vae_state_dict:
            new_ckpt[f"decoder.up_blocks.{i}.upsamplers.0.conv.weight"] = vae_state_dict[
                f"decoder.up.{block_id}.upsample.conv.weight"
            ]
            new_ckpt[f"decoder.up_blocks.{i}.upsamplers.0.conv.bias"] = vae_state_dict[
                f"decoder.up.{block_id}.upsample.conv.bias"
            ]

    for i in (1, 2):
        resnets = [k for k in vae_state_dict if f"decoder.mid.block_{i}" in k]
        _update_resnet(resnets, f"mid.block_{i}", f"mid_block.resnets.{i - 1}")

    dec_mid_attn = [k for k in vae_state_dict if "decoder.mid.attn" in k]
    _update_attn(dec_mid_attn, "mid.attn_1", "mid_block.attentions.0")

    return new_ckpt


class Flux3KleinService:
    """
    FLUX.3 Image Klein 单文件 DiT/VAE 加载与 ModularPipeline 调度器。
    严格移除 prompt_upsampler 子模块并启用 ComponentsManager.enable_auto_cpu_offload 以适配 22GB L4。
    """

    def __init__(self) -> None:
        self._pipe: Any = None
        self._manager: Any = None

        self._offload_mode: bool = False
        vram_manager.register_model(
            model_id="flux3_klein",
            loader=self.load,
            unloader=self.unload,
            ram_loader=self.load_to_ram,
            ram_unloader=self.unload,
            state_probe=self.probe_state,
        )

    @staticmethod
    def _should_use_cpu_offload() -> bool:
        """22.5GB L4 启用 auto_cpu_offload 防 OOM；>=36GB 大显存卡（A100/G4）全量常驻 GPU 提速。"""
        gpu = vram_manager.get_gpu_stats(force=False)
        if not gpu.get("cuda_available"):
            return False
        return 0 < float(gpu.get("vram_total_gb") or 0.0) < 36.0

    def probe_state(self) -> Dict[str, Any]:
        parts = (
            {k: getattr(self._pipe, k, None) for k in ("transformer", "vae", "text_encoder")}
            if self._pipe
            else {}
        )
        state = inspect_components(parts)
        state["offload_hooks"] = self._offload_mode
        if self._offload_mode:
            # ComponentsManager installs its own Accelerate hook directly on each registered module.
            hooks = getattr(self._manager, "model_hooks", None) or ()
            attached = {
                id(h.model)
                for h in hooks
                if h.hook is getattr(h.model, "_hf_hook", None) and str(h.hook.execution_device) == "cuda:0"
            }
            armed = self._should_use_cpu_offload() and all(
                id(module) in attached for module in parts.values()
            )
            return managed_state(state, "cuda:auto_offload", armed)
        return state

    def _build_pipeline(self) -> None:
        local_dir = disk_sync_manager.resolve_local_model_dir("flux3_klein")

        import safetensors.torch
        import torch
        from diffusers import (
            AutoencoderKLFlux2,
            ComponentsManager,
            Flux3Transformer2DModel,
        )
        from diffusers.modular_pipelines import Flux3DistilledAutoBlocks

        try:
            flux_dir = str(local_dir)

            # 1. 先加载轻量 VAE（~335MB），内置官方 BFL->Diffusers 键映射
            vram_manager.set_stage("[1/3] 从本地磁盘加载 VAE 权重")
            vae = AutoencoderKLFlux2.from_config(
                AutoencoderKLFlux2.load_config(f"{flux_dir}/vae", local_files_only=True)
            )
            vae_raw_sd = safetensors.torch.load_file(f"{flux_dir}/ae.safetensors")
            vae_sd = convert_flux2_vae_state_dict(vae_raw_sd, vae.config)
            incompat = vae.load_state_dict(vae_sd, strict=False)
            if incompat.missing_keys:
                raise ValueError(f"FLUX VAE 缺少必需权重 {incompat.missing_keys[:6]}")
            vae.to(torch.float32).eval()
            del vae_raw_sd, vae_sd

            # 2. 再加载根目录单文件 BF16 蒸馏版 DiT
            vram_manager.set_stage("[2/3] 从本地磁盘加载 DiT 主权重")
            transformer = Flux3Transformer2DModel.from_single_file(
                f"{flux_dir}/model.safetensors",
                config=flux_dir,
                local_files_only=True,
                subfolder="transformer",
                torch_dtype=torch.bfloat16,
            )

            blocks = Flux3DistilledAutoBlocks()
            if "prompt_upsampler" in blocks.sub_blocks:
                blocks.sub_blocks.pop("prompt_upsampler")

            mgr = ComponentsManager()
            vram_manager.set_stage("[3/3] 从本地磁盘加载文本编码器")
            pipe = blocks.init_pipeline(flux_dir, components_manager=mgr)
            needed = ["text_encoder", "tokenizer"]
            if pipe.scheduler is None:
                needed.append("scheduler")
            for name in needed:
                spec = pipe.get_component_spec(name)
                source = Path(str(spec.pretrained_model_name_or_path))
                component_dir = (source / (spec.subfolder or "")).resolve()
                if (
                    not source.is_absolute()
                    or not component_dir.is_relative_to(local_dir)
                    or not component_dir.is_dir()
                ):
                    raise ValueError(f"FLUX {name} 未绑定已验证的 SSD 快照")
            pipe.load_components(names=needed, local_files_only=True, dtype={"text_encoder": torch.bfloat16})
            if any(getattr(pipe, name, None) is None for name in needed):
                raise ValueError("FLUX 本地组件不完整")
            pipe.update_components(transformer=transformer, vae=vae)

            materialize_cpu_weights(
                {name: getattr(pipe, name) for name in ("transformer", "vae", "text_encoder")}
            )
            self._pipe = pipe
            self._manager = mgr
            self._offload_mode = False
            vram_manager.set_stage("FLUX.3 内存就绪")
        except Exception:
            self.unload()
            raise

    def load(self) -> None:
        """从系统内存将 FLUX.3 Klein 激活/迁入 GPU 显存（严禁跳过内存直接读盘）。"""
        import torch

        if self._pipe is None:
            raise GatewayError(
                code="ram_required",
                message="FLUX.3 Image Klein 尚未入驻系统内存，请先点击「入驻内存」",
                status_code=409,
            )
        if not self.probe_state()["in_vram"] and torch.cuda.is_available():
            if self._should_use_cpu_offload():
                if self._manager is None:
                    raise RuntimeError("FLUX 组件管理器缺失")
                vram_manager.set_stage("绑定 L4 按需迁移钩子")
                self._offload_mode = True
                self._manager.enable_auto_cpu_offload(device="cuda:0")
                return
            comps = ("transformer", "vae", "text_encoder")
            for idx, name in enumerate(comps):
                vram_manager.set_stage(f"迁入显存 [{idx + 1}/{len(comps)}] {name}", 100.0 * idx / len(comps))
                getattr(self._pipe, name).to("cuda")

            vram_manager.set_stage("FLUX.3 显存就绪")

    def load_to_ram(self) -> None:
        """将 FLUX.3 Klein 从本地高速磁盘加载（或从显存退回）至系统内存 CPU RAM。"""
        if self._pipe is not None:
            vram_manager.set_stage("将 FLUX.3 从显存退回系统内存")
            if self._offload_mode:
                self._manager.disable_auto_cpu_offload()
                # If enable() failed before publishing model_hooks, detach partially installed hooks too.
                for name in ("transformer", "vae", "text_encoder"):
                    module = getattr(self._pipe, name)
                    if getattr(module, "_hf_hook", None) is not None:
                        from accelerate.hooks import remove_hook_from_module

                        remove_hook_from_module(module)
            for name in ("transformer", "vae", "text_encoder"):
                getattr(self._pipe, name).to("cpu")

            self._offload_mode = False
            free_cuda_memory()
            vram_manager.set_stage("FLUX.3 已退回系统内存")
            logger.info("FLUX.3 Image Klein 已撤回至系统内存 (RAM)，GPU 显存已释放")
            return
        if not vram_manager.allow_cold_ram:
            raise GatewayError("residency_lost", "原模型实例已丢失，请手动重新入驻内存", status_code=409)
        self._build_pipeline()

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

        self._offload_mode = False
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
                resolved = resolve_media_source(src, ".png", task_id)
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
            task_manager.add_event(
                task_id,
                "解析参数",
                f"{width}×{height} · {req.num_inference_steps} 步 · {req.num_images} 张 · 参考图 {len(ref_pil_images)} 张 · 起始 seed={base_seed}",
            )

            with vram_manager.acquire("flux3_klein", auto_load=False, task_id=task_id):
                task_manager.check_cancelled(task_id)
                task_manager.add_event(task_id, "模型就绪", "FLUX.3 Image Klein 已在 GPU 显存就绪，开始生成")
                pipe = self._pipe
                total_imgs = max(1, req.num_images)
                for idx in range(req.num_images):
                    task_manager.check_cancelled(task_id)
                    cur_seed = (base_seed + idx) % (2**31)
                    base_pct = (idx / total_imgs) * 100.0
                    vram_manager.set_stage(
                        f"生图推理中 第 {idx + 1}/{total_imgs} 张 (0/{req.num_inference_steps} 步)",
                        progress_pct=base_pct,
                    )

                    def _on_step_end(
                        _pipe: Any, step_index: int, _ts: Any, cb_kwargs: Dict[str, Any]
                    ) -> Dict[str, Any]:
                        task_manager.check_cancelled(task_id)
                        step_no = step_index + 1
                        pct = ((idx + step_no / max(1, req.num_inference_steps)) / total_imgs) * 100.0
                        vram_manager.set_stage(
                            f"生图推理中 第 {idx + 1}/{total_imgs} 张 ({step_no}/{req.num_inference_steps} 步)",
                            progress_pct=pct,
                        )
                        return cb_kwargs

                    kwargs: Dict[str, Any] = {
                        "prompt": effective_prompt,
                        "width": width,
                        "height": height,
                        "num_inference_steps": req.num_inference_steps,
                        "generator": torch.Generator("cpu").manual_seed(cur_seed),
                        "output": "images",
                    }
                    kwargs["max_sequence_length"] = req.max_sequence_length
                    if ref_pil_images:
                        kwargs["image"] = ref_pil_images

                    scheduler = pipe.scheduler
                    step = scheduler.step
                    previous = scheduler.__dict__.get("step")
                    calls = 0

                    def sampling_step(*args, **kw):
                        nonlocal calls
                        task_manager.check_cancelled(task_id)
                        res = step(*args, **kw)
                        _on_step_end(pipe, calls, None, {})
                        calls += 1
                        return res

                    scheduler.step = sampling_step
                    try:
                        out = pipe(**kwargs)
                        if calls != req.num_inference_steps:
                            raise GatewayError(
                                "sampling_capability_mismatch",
                                f"采样回调 {calls}/{req.num_inference_steps}",
                                status_code=500,
                            )
                    finally:
                        if previous is None:
                            del scheduler.step
                        else:
                            scheduler.step = previous
                    task_manager.check_cancelled(task_id)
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
                    dst_path = str(task_manager.output_dir(task_id) / fname)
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
                    task_manager.add_event(
                        task_id,
                        "产物落盘",
                        f"已生成第 {idx + 1}/{req.num_images} 张图像 ({img.width}×{img.height} · seed={cur_seed} · {fname})",
                        status="ok",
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

"""Gateway-owned ComfyUI nodes. Node execution uses the existing weight handles."""

import asyncio
import ctypes
import gc
import hmac
import importlib.util
import json
import os
import sys
import threading
from pathlib import Path

import torch
import comfy.model_management as mm
import comfy.sd as sd
import comfy.utils
from aiohttp import web
from server import PromptServer

# ComfyUI has its own top-level "app" package. Import only our standalone tensor probe.
probe_path = Path(__file__).resolve().parents[2] / "core" / "residency.py"
probe_spec = importlib.util.spec_from_file_location("ai_studio_tensor_probe", probe_path)
tensor_probe = importlib.util.module_from_spec(probe_spec)
probe_spec.loader.exec_module(tensor_probe)

weights = {}
managed_handles = None
compact = os.getenv("AI_STUDIO_H3_COMPACT") == "1"
phase = None
lock = threading.Lock()
cpu = torch.device("cpu")


class TensorValues:
    def parameters(self):
        return weights["lora"].values()


def state():
    if phase:
        return dict(
            in_ram=False, in_vram=False, evidence_status="unknown", device_detail="transition", stage=phase
        )
    if not weights:
        return tensor_probe.inspect_components({})
    parts = {k: v.model for k, v in patchers().items()}
    parts["lora"] = TensorValues()
    observed = tensor_probe.inspect_components(parts)
    if compact:
        observed["managed_activation_bytes"] = mm.minimum_inference_memory()
        if managed_handles is not None:
            current = patchers()
            armed = all(
                handle is current[name] and str(handle.load_device) == "cuda:0"
                for name, handle in managed_handles.items()
            )
            return tensor_probe.managed_state(observed, "comfyui:managed_vram", armed)
    return observed


def patchers():
    return {
        "unet": weights["unet"],
        "clip": weights["clip"].patcher,
        "video": weights["video"].patcher,
        "audio": weights["audio"].patcher,
    }


def transition(action, allow_cold):
    global phase, managed_handles
    with lock, torch.inference_mode():
        try:
            phase = "核对受管权重"
            if action == "ram" and not weights:
                if not allow_cold:
                    raise ValueError("原 Comfy 权重实例已丢失")
                root = Path(os.environ["AI_STUDIO_H3_SNAPSHOT"])
                paths = [root / p for p in json.loads(os.environ["AI_STUDIO_H3_FILES"])]
                if any(p.resolve() != p or not p.is_file() for p in paths):
                    raise ValueError("本地 SSD 快照已失效")
                opts = dict(load_device=cpu, offload_device=cpu, initial_device=cpu)
                handles = {}
                phase = "加载 UNET"
                handles["unet"] = sd.load_diffusion_model(
                    str(paths[0]), model_options=opts, disable_dynamic=True
                )
                phase = "加载文本编码器"
                handles["clip"] = sd.load_clip(
                    ckpt_paths=[str(paths[1])],
                    clip_type=sd.CLIPType.MINIMAX,
                    model_options=opts,
                    disable_dynamic=True,
                )
                for key, path in zip(("video", "audio"), paths[2:4]):
                    phase = f"加载 {key} VAE"
                    values, meta = comfy.utils.load_torch_file(str(path), return_metadata=True)
                    vae = sd.VAE(
                        sd=values,
                        device=cpu,
                        dtype=torch.float16 if key == "video" else torch.float32,
                        metadata=meta,
                    )
                    vae.throw_exception_if_invalid()
                    handles[key] = vae
                    del values
                phase = "加载 LoRA"
                handles["lora"], handles["lora_meta"] = comfy.utils.load_torch_file(
                    str(paths[4]), safe_load=True, return_metadata=True
                )
                weights.update(handles)
            elif action == "unloaded":
                phase = "释放受管权重"
                managed_handles = None
                if weights:
                    mm.unload_all_models()
                    for patcher in patchers().values():
                        mm.unload_model_and_clones(patcher)
                        patcher.unpatch_model(device_to=cpu)
                    weights.clear()
                gc.collect()
                if torch.cuda.is_initialized():
                    torch.cuda.empty_cache()
                if sys.platform.startswith("linux"):
                    try:
                        ctypes.CDLL("libc.so.6").malloc_trim(0)
                    except OSError:
                        pass
            elif action in ("ram", "vram"):
                if not weights:
                    raise ValueError("请先入驻系统内存")
                target = cpu if action == "ram" else mm.get_torch_device()
                patches = patchers()
                if action == "ram":
                    managed_handles = None
                    # The /free unload_models operation, synchronously inside our private engine.
                    # A queued /free flag could otherwise run after the next manual activation.
                    mm.unload_all_models()
                for name, patcher in patches.items():
                    phase = f"迁移 {name} 至 {target}"
                    patcher.offload_device = cpu
                    if action == "ram":
                        mm.unload_model_and_clones(patcher)
                        patcher.unpatch_model(device_to=cpu)
                        patcher.model.to(cpu)
                    patcher.load_device = target
                    if name in ("audio", "video"):
                        weights[name].device = target
                if action == "vram":
                    if compact:
                        mm.load_models_gpu([patches["unet"]], force_full_load=False)
                        if not any(
                            entry.model is patches["unet"] and entry.device == target
                            for entry in mm.current_loaded_models
                        ):
                            raise RuntimeError("ComfyUI 未登记本次加载的 UNET")
                        managed_handles = patches
                    else:
                        mm.load_models_gpu(list(patches.values()), force_full_load=True)
                if not compact or action == "ram":
                    for name, value in weights["lora"].items():
                        weights["lora"][name] = value.to(target)
            else:
                raise ValueError("未知迁移目标")
        finally:
            phase = None
    return state()


def authorized(request):
    key = os.environ.get("AI_STUDIO_COMFY_TOKEN", "")
    return bool(key and hmac.compare_digest(request.headers.get("X-Gateway-Owner", ""), key))


@PromptServer.instance.routes.get("/gateway/residency")
async def probe(request):
    if not authorized(request):
        raise web.HTTPForbidden()
    return web.json_response(state())


@PromptServer.instance.routes.post("/gateway/residency")
async def migrate(request):
    if not authorized(request):
        raise web.HTTPForbidden()
    data = await request.json()
    action = data["target"]
    try:
        return web.json_response(await asyncio.to_thread(transition, action, data.get("allow_cold") is True))
    except Exception as exc:
        return web.json_response({"error": str(exc)}, status=409)


class GatewayH3Weights:
    CATEGORY = "gateway"
    FUNCTION = "get"
    RETURN_TYPES = ("MODEL", "CLIP", "VAE", "VAE")

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"strength": ("FLOAT", {"default": 0.0, "min": 0.0, "max": 10.0})}}

    def get(self, strength):
        if not state()["in_vram"]:
            raise RuntimeError("MiniMax-H3 组件不在显存")
        unet = weights["unet"]
        if strength:
            unet, _ = sd.load_lora_for_models(
                unet, None, weights["lora"], strength, 0, lora_metadata=weights["lora_meta"]
            )
        return unet, weights["clip"], weights["video"], weights["audio"]


NODE_CLASS_MAPPINGS = {"GatewayH3Weights": GatewayH3Weights}

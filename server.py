import os
import gc
import glob
import json
import time
import uuid
import shutil
import threading
import subprocess
from typing import Optional, Dict, Any

import requests
import torch
import safetensors.torch
from PIL import Image
from fastapi import FastAPI, UploadFile, File, Form, Header, Query, HTTPException, Depends, Request
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

APP_ROOT = os.path.dirname(os.path.abspath(__file__))
BASE_DIR = os.environ.get("AI_STUDIO_DRIVE_DIR", "/content/drive/MyDrive/AI_Studio")
OUT_DIR = f"{BASE_DIR}/outputs"
TMP_DIR = "/content/api_tmp"
COMFY_DIR = os.environ.get("COMFY_DIR", "/content/ComfyUI")
COMFY_URL = "http://127.0.0.1:8188"
ASR_PYTHON = os.environ.get("ASR_PYTHON", "/content/asr_venv/bin/python")
ASR_WORKER = os.path.join(APP_ROOT, "asr_worker.py")
INDEX_HTML = os.path.join(APP_ROOT, "static", "index.html")
API_KEY = os.environ.get("API_KEY", "sk-studio-8888")

os.makedirs(OUT_DIR, exist_ok=True)
os.makedirs(TMP_DIR, exist_ok=True)

app = FastAPI(title="AI Studio 6-in-1 Model Gateway", version="2.0.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


def verify_key(
    x_api_key: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
    api_key: Optional[str] = Query(default=None),
):
    token = x_api_key or api_key
    if not token and authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
    if token != API_KEY:
        raise HTTPException(status_code=401, detail="Invalid or missing API Key")
    return token


def public_file_url(request: Request, filename: str) -> str:
    proto = request.headers.get("x-forwarded-proto", request.url.scheme)
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
    return f"{proto}://{host}/v1/files/{filename}?api_key={API_KEY}"


def save_input_file(upload: Optional[UploadFile], url: Optional[str], default_ext: str) -> str:
    dst = os.path.join(TMP_DIR, f"{uuid.uuid4().hex}{default_ext}")
    if upload is not None:
        ext = os.path.splitext(upload.filename or "")[1] or default_ext
        dst = os.path.join(TMP_DIR, f"{uuid.uuid4().hex}{ext}")
        with open(dst, "wb") as out:
            shutil.copyfileobj(upload.file, out)
        return dst
    if url:
        r = requests.get(url, stream=True, timeout=120)
        r.raise_for_status()
        with open(dst, "wb") as out:
            for chunk in r.iter_content(chunk_size=1024 * 1024):
                out.write(chunk)
        return dst
    raise HTTPException(status_code=400, detail="请上传文件或提供对应的 URL")


# ================= 动态显存调度器 =================
gpu_lock = threading.Lock()
state: Dict[str, Any] = {
    "resident": None,
    "mt_model": None,
    "mt_tokenizer": None,
    "flux_pipe": None,
    "flux_manager": None,
    "comfy_proc": None,
}
tasks: Dict[str, Dict[str, Any]] = {}


def _free_torch():
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()
        torch.cuda.ipc_collect()


def unload_except(keep: Optional[str] = None):
    if state["resident"] == keep and keep is not None:
        return
    if state["mt_model"] is not None and keep != "hy_mt3":
        state["mt_model"] = None
        state["mt_tokenizer"] = None
    if state["flux_pipe"] is not None and keep != "flux3":
        state["flux_pipe"] = None
        state["flux_manager"] = None
    if state["resident"] == "comfy_h3" and keep != "comfy_h3":
        try:
            requests.post(f"{COMFY_URL}/free", json={"unload_models": True, "free_memory": True}, timeout=15)
        except Exception:
            pass
    state["resident"] = keep
    _free_torch()


def ensure_comfy_running():
    try:
        if requests.get(f"{COMFY_URL}/system_stats", timeout=2).status_code == 200:
            return
    except Exception:
        pass
    if state["comfy_proc"] is None or state["comfy_proc"].poll() is not None:
        log_f = open("/content/comfyui.log", "a")
        state["comfy_proc"] = subprocess.Popen(
            ["python3", "main.py", "--listen", "127.0.0.1", "--port", "8188", "--disable-auto-launch"],
            cwd=COMFY_DIR,
            stdout=log_f,
            stderr=subprocess.STDOUT,
        )
    for _ in range(60):
        try:
            if requests.get(f"{COMFY_URL}/system_stats", timeout=2).status_code == 200:
                return
        except Exception:
            time.sleep(2)
    raise RuntimeError("ComfyUI 引擎启动超时，请查看 /content/comfyui.log")


# ================= 可视化控制台首页 =================
@app.get("/", response_class=HTMLResponse)
def serve_console():
    if not os.path.exists(INDEX_HTML):
        return HTMLResponse("<h3>Console HTML not found in static/index.html</h3>", status_code=404)
    with open(INDEX_HTML, "r", encoding="utf-8") as f:
        return HTMLResponse(f.read())


# ================= 1. 健康状态与文件下载 =================
@app.get("/v1/health")
def health():
    free_gb, total_gb = 0.0, 0.0
    if torch.cuda.is_available():
        free_b, total_b = torch.cuda.mem_get_info()
        free_gb, total_gb = round(free_b / 1024**3, 2), round(total_b / 1024**3, 2)
    return {
        "status": "ok",
        "gpu": torch.cuda.get_device_name(0) if torch.cuda.is_available() else "cpu",
        "vram_free_gb": free_gb,
        "vram_total_gb": total_gb,
        "resident_model": state["resident"],
    }


@app.get("/v1/files/{filename}", dependencies=[Depends(verify_key)])
def download_file(filename: str):
    safe_name = os.path.basename(filename)
    path = os.path.join(OUT_DIR, safe_name)
    if not os.path.exists(path):
        raise HTTPException(status_code=404, detail="文件不存在")
    return FileResponse(path, filename=safe_name)


@app.post("/v1/system/unload", dependencies=[Depends(verify_key)])
def manual_unload():
    with gpu_lock:
        unload_except(None)
    return {"status": "cleared"}


# ================= 2. 人声与背景音分离 (BS-RoFormer) =================
@app.post("/v1/audio/separate", dependencies=[Depends(verify_key)])
def audio_separate(
    request: Request,
    file: Optional[UploadFile] = File(default=None),
    audio_url: Optional[str] = Form(default=None),
):
    in_path = save_input_file(file, audio_url, ".wav")
    try:
        with gpu_lock:
            unload_except(None)
            from audio_separator.separator import Separator

            sep = Separator(model_file_dir=f"{BASE_DIR}/models/separation", output_dir=OUT_DIR, output_format="WAV")
            sep.load_model(model_filename="model_bs_roformer_ep_317_sdr_12.9755.ckpt")
            out_files = sep.separate(in_path)
            del sep
            _free_torch()
        names = [os.path.basename(p) for p in out_files]
        return {
            "files": names,
            "urls": [public_file_url(request, n) for n in names],
        }
    finally:
        if os.path.exists(in_path):
            os.remove(in_path)


# ================= 3. 语音识别 + 逐词时间戳对齐 (Qwen3-ASR) =================
@app.post("/v1/audio/transcribe", dependencies=[Depends(verify_key)])
def audio_transcribe(
    file: Optional[UploadFile] = File(default=None),
    audio_url: Optional[str] = Form(default=None),
    language: Optional[str] = Form(default=None),
    return_timestamps: bool = Form(default=True),
):
    in_path = save_input_file(file, audio_url, ".wav")
    payload = json.dumps(
        {
            "audio_path": in_path,
            "language": language,
            "return_timestamps": return_timestamps,
            "asr_dir": f"{BASE_DIR}/models/qwen3_asr",
            "aligner_dir": f"{BASE_DIR}/models/qwen3_aligner",
        }
    )
    try:
        with gpu_lock:
            unload_except(None)
            proc = subprocess.run(
                [ASR_PYTHON, ASR_WORKER, payload],
                capture_output=True,
                text=True,
                timeout=600,
            )
            if proc.returncode != 0:
                raise HTTPException(status_code=500, detail=f"ASR 执行报错: {proc.stderr[-800:]}")
            out = proc.stdout
            s = out.find("===ASR_JSON_START===")
            e = out.find("===ASR_JSON_END===")
            if s == -1 or e == -1:
                raise HTTPException(status_code=500, detail=f"ASR 输出解析异常: {out[-500:]}")
            return json.loads(out[s + len("===ASR_JSON_START===") : e].strip())
    finally:
        if os.path.exists(in_path):
            os.remove(in_path)


# ================= 4. 混元多语种高质量翻译 (Hy-MT3-7B) =================
class TranslateReq(BaseModel):
    text: str
    target_lang: str = "Chinese"
    glossary: Optional[Dict[str, str]] = None
    max_new_tokens: int = 1024


@app.post("/v1/text/translate", dependencies=[Depends(verify_key)])
def text_translate(req: TranslateReq):
    from transformers import AutoTokenizer, AutoModelForCausalLM

    with gpu_lock:
        if state["resident"] != "hy_mt3" or state["mt_model"] is None:
            unload_except("hy_mt3")
            mt_dir = f"{BASE_DIR}/models/hy_mt3/Hy-MT3-7B"
            state["mt_tokenizer"] = AutoTokenizer.from_pretrained(mt_dir)
            state["mt_model"] = AutoModelForCausalLM.from_pretrained(mt_dir, dtype=torch.bfloat16, device_map="cuda:0")
            state["resident"] = "hy_mt3"

        tok = state["mt_tokenizer"]
        mdl = state["mt_model"]
        prompt = (
            f"Translate the following text into {req.target_lang}. "
            f"Note that you should only output the translated result without any additional explanation: {req.text}"
        )
        if req.glossary:
            g_str = "\n".join(f"{k} translates to {v}" for k, v in req.glossary.items())
            prompt = f"Reference the following translations:\n{g_str}\n\n{prompt}"

        enc = tok.apply_chat_template(
            [{"role": "user", "content": prompt}],
            tokenize=True,
            add_generation_prompt=True,
            return_tensors="pt",
        )
        if isinstance(enc, torch.Tensor):
            input_ids = enc.to(mdl.device)
            gen_in = {"input_ids": input_ids}
        else:
            enc = enc.to(mdl.device)
            input_ids = enc["input_ids"]
            gen_in = dict(enc)

        with torch.inference_mode():
            out_ids = mdl.generate(**gen_in, max_new_tokens=req.max_new_tokens, do_sample=False)
        res_text = tok.decode(out_ids[0, input_ids.shape[-1] :], skip_special_tokens=True).strip()
        return {"translated_text": res_text, "target_lang": req.target_lang}


# ================= 5. FLUX.3 Klein 生图与改图（异步队列） =================
class ImageGenReq(BaseModel):
    prompt: str
    width: int = 1024
    height: int = 1024
    steps: int = 16
    seed: Optional[int] = None
    ref_image_url: Optional[str] = None


def _load_flux3():
    from diffusers import AutoencoderKLFlux2, ComponentsManager, Flux3Transformer2DModel
    from diffusers.modular_pipelines import Flux3DistilledAutoBlocks

    flux_dir = f"{BASE_DIR}/models/flux3_klein"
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
        from diffusers.loaders.single_file_utils import convert_flux2_vae_checkpoint_to_diffusers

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
    mgr.enable_auto_cpu_offload(device="cuda")
    pipe = blocks.init_pipeline(flux_dir, components_manager=mgr)
    pipe.load_components(names=["text_encoder", "tokenizer"], dtype={"default": torch.bfloat16})
    pipe.update_components(transformer=transformer, vae=vae)
    state["flux_pipe"] = pipe
    state["flux_manager"] = mgr
    state["resident"] = "flux3"


def _run_image_task(task_id: str, req: ImageGenReq, prefix: str):
    tasks[task_id]["status"] = "running"
    ref_path = None
    try:
        ref_imgs = None
        if req.ref_image_url:
            ref_path = save_input_file(None, req.ref_image_url, ".png")
            ref_imgs = [Image.open(ref_path).convert("RGB")]
        seed = req.seed if req.seed is not None else int(time.time() * 1000) % (2**31)
        with gpu_lock:
            if state["resident"] != "flux3" or state["flux_pipe"] is None:
                unload_except("flux3")
                _load_flux3()
            pipe = state["flux_pipe"]
            kwargs = dict(
                prompt=req.prompt,
                width=(req.width // 16) * 16,
                height=(req.height // 16) * 16,
                num_inference_steps=req.steps,
                generator=torch.Generator("cpu").manual_seed(seed),
                output="images",
            )
            if ref_imgs:
                kwargs["image"] = ref_imgs
            out = pipe(**kwargs)
            img = out[0] if isinstance(out, list) else out["images"][0]
            fname = f"flux3_{task_id}.png"
            img.save(os.path.join(OUT_DIR, fname))
        tasks[task_id].update(
            {
                "status": "succeeded",
                "seed": seed,
                "filename": fname,
                "url": f"{prefix}/v1/files/{fname}?api_key={API_KEY}",
            }
        )
    except Exception as e:
        tasks[task_id].update({"status": "failed", "error": str(e)})
    finally:
        if ref_path and os.path.exists(ref_path):
            os.remove(ref_path)


@app.post("/v1/image/generate", dependencies=[Depends(verify_key)])
def submit_image_gen(req: ImageGenReq, request: Request):
    task_id = uuid.uuid4().hex[:12]
    proto = request.headers.get("x-forwarded-proto", request.url.scheme)
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
    prefix = f"{proto}://{host}"
    tasks[task_id] = {"task_id": task_id, "type": "image", "status": "queued", "created_at": time.time()}
    threading.Thread(target=_run_image_task, args=(task_id, req, prefix), daemon=True).start()
    return {"task_id": task_id, "status": "queued", "poll_url": f"{prefix}/v1/tasks/{task_id}"}


# ================= 6. MiniMax-H3 原生有声视频生成（异步队列） =================
class VideoGenReq(BaseModel):
    prompt: str
    width: int = 864
    height: int = 480
    duration_sec: float = 5.0
    use_turbo_lora: bool = True
    steps: Optional[int] = None
    seed: Optional[int] = None
    first_frame_url: Optional[str] = None


def _run_video_task(task_id: str, req: VideoGenReq, prefix: str):
    tasks[task_id]["status"] = "running"
    try:
        with gpu_lock:
            unload_except("comfy_h3")
            ensure_comfy_running()
            state["resident"] = "comfy_h3"

            w = max(256, (req.width // 32) * 32)
            h = max(256, (req.height // 32) * 32)
            raw_f = max(5, round(req.duration_sec * 24))
            length = raw_f + (5 - (raw_f % 17)) % 17
            seed = req.seed if req.seed is not None else int(time.time() * 1000) % (2**48)
            steps = req.steps if req.steps is not None else (4 if req.use_turbo_lora else 20)

            wf: Dict[str, Any] = {
                "1": {
                    "class_type": "UNETLoader",
                    "inputs": {
                        "unet_name": "minimax_h3_fl2va_pruned_int8_convrot.safetensors",
                        "weight_dtype": "default",
                    },
                },
                "3": {
                    "class_type": "CLIPLoader",
                    "inputs": {
                        "clip_name": "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors",
                        "type": "minimax",
                        "device": "default",
                    },
                },
                "4": {"class_type": "VAELoader", "inputs": {"vae_name": "minimax_h3_video_vae_fp16.safetensors"}},
                "5": {"class_type": "VAELoader", "inputs": {"vae_name": "minimax_h3_audio_vae_fp32.safetensors"}},
            }
            model_ref = ["1", 0]
            if req.use_turbo_lora:
                wf["2"] = {
                    "class_type": "LoraLoaderModelOnly",
                    "inputs": {
                        "model": ["1", 0],
                        "lora_name": "minimax_h3_fl2v_turbo_4step_v1.0_768p_comfyui_bf16.safetensors",
                        "strength_model": 1.0,
                    },
                }
                model_ref = ["2", 0]

            h3_inputs: Dict[str, Any] = {
                "clip": ["3", 0],
                "vae": ["4", 0],
                "prompt": req.prompt,
                "width": w,
                "height": h,
                "length": length,
            }
            if req.first_frame_url:
                os.makedirs(f"{COMFY_DIR}/input", exist_ok=True)
                img_name = f"in_{task_id}.png"
                tmp_img = save_input_file(None, req.first_frame_url, ".png")
                Image.open(tmp_img).convert("RGB").save(f"{COMFY_DIR}/input/{img_name}")
                os.remove(tmp_img)
                wf["13"] = {"class_type": "LoadImage", "inputs": {"image": img_name}}
                h3_inputs["first_frame"] = ["13", 0]

            wf["6"] = {"class_type": "MiniMaxH3ImageToVideo", "inputs": h3_inputs}
            wf["7"] = {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "res_multistep"}}
            wf["8"] = {
                "class_type": "BasicScheduler",
                "inputs": {"model": model_ref, "scheduler": "simple", "steps": steps, "denoise": 1.0},
            }
            wf["9"] = {"class_type": "BasicGuider", "inputs": {"model": model_ref, "conditioning": ["6", 0]}}
            wf["10"] = {"class_type": "RandomNoise", "inputs": {"noise_seed": seed}}
            wf["11"] = {
                "class_type": "SamplerCustomAdvanced",
                "inputs": {
                    "noise": ["10", 0],
                    "guider": ["9", 0],
                    "sampler": ["7", 0],
                    "sigmas": ["8", 0],
                    "latent_image": ["6", 1],
                },
            }
            wf["12"] = {"class_type": "VAEDecode", "inputs": {"samples": ["11", 0], "vae": ["4", 0]}}
            wf["14"] = {"class_type": "VAEDecodeAudio", "inputs": {"samples": ["11", 0], "vae": ["5", 0]}}

            cv_info = (
                requests.get(f"{COMFY_URL}/object_info/CreateVideo", timeout=10)
                .json()
                .get("CreateVideo", {})
                .get("input", {})
            )
            cv_all = {**cv_info.get("required", {}), **cv_info.get("optional", {})}
            cv_inputs: Dict[str, Any] = {"images": ["12", 0], "fps": 24.0}
            if "audio" in cv_all:
                cv_inputs["audio"] = ["14", 0]
            wf["15"] = {"class_type": "CreateVideo", "inputs": cv_inputs}

            sv_info = (
                requests.get(f"{COMFY_URL}/object_info/SaveVideo", timeout=10)
                .json()
                .get("SaveVideo", {})
                .get("input", {})
            )
            sv_req = sv_info.get("required", {})
            sv_inputs: Dict[str, Any] = {"video": ["15", 0], "filename_prefix": f"h3_{task_id}"}
            if "format" in sv_req:
                sv_inputs["format"] = "auto"
            if "codec" in sv_req:
                sv_inputs["codec"] = "auto"
            wf["16"] = {"class_type": "SaveVideo", "inputs": sv_inputs}

            resp = requests.post(f"{COMFY_URL}/prompt", json={"prompt": wf}, timeout=30)
            if resp.status_code != 200:
                raise RuntimeError(f"ComfyUI 提交失败: {resp.text}")
            prompt_id = resp.json()["prompt_id"]

            while True:
                time.sleep(2)
                hist = requests.get(f"{COMFY_URL}/history/{prompt_id}", timeout=10).json()
                if prompt_id in hist:
                    st = hist[prompt_id].get("status", {})
                    if st.get("status_str") == "error":
                        raise RuntimeError(f"ComfyUI 执行报错: {st.get('messages')}")
                    break

            matches = sorted(glob.glob(f"{COMFY_DIR}/output/h3_{task_id}*"))
            if not matches:
                raise RuntimeError("未找到生成的视频文件")
            src_vid = matches[-1]
            ext = os.path.splitext(src_vid)[1] or ".mp4"
            fname = f"h3_{task_id}{ext}"
            shutil.copy2(src_vid, os.path.join(OUT_DIR, fname))

        tasks[task_id].update(
            {
                "status": "succeeded",
                "seed": seed,
                "filename": fname,
                "url": f"{prefix}/v1/files/{fname}?api_key={API_KEY}",
            }
        )
    except Exception as e:
        tasks[task_id].update({"status": "failed", "error": str(e)})


@app.post("/v1/video/generate", dependencies=[Depends(verify_key)])
def submit_video_gen(req: VideoGenReq, request: Request):
    task_id = uuid.uuid4().hex[:12]
    proto = request.headers.get("x-forwarded-proto", request.url.scheme)
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
    prefix = f"{proto}://{host}"
    tasks[task_id] = {"task_id": task_id, "type": "video", "status": "queued", "created_at": time.time()}
    threading.Thread(target=_run_video_task, args=(task_id, req, prefix), daemon=True).start()
    return {"task_id": task_id, "status": "queued", "poll_url": f"{prefix}/v1/tasks/{task_id}"}


@app.get("/v1/tasks/{task_id}", dependencies=[Depends(verify_key)])
def get_task_status(task_id: str):
    if task_id not in tasks:
        raise HTTPException(status_code=404, detail="任务不存在")
    return tasks[task_id]

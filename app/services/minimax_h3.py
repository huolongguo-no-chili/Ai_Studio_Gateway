"""Comfy-Org/MiniMax-H3 视频生成服务（通过本地无头 ComfyUI 127.0.0.1:8188 驱动）。"""

from __future__ import annotations

import glob
import logging
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests
from PIL import Image

from app.auth import build_file_url
from app.config import settings
from app.core.media import cleanup_temp_files, resolve_media_source
from app.core.model_cache import disk_sync_manager
from app.core.task_manager import task_manager
from app.core.vram_manager import free_ram_memory, vram_manager
from app.errors import GatewayError
from app.schemas.minimax_h3 import MiniMaxH3Request

logger = logging.getLogger("gateway.service.minimax_h3")


class MiniMaxH3Service:
    """MiniMax-H3 无头 ComfyUI 工作流编排与生命周期管理。"""

    def __init__(self) -> None:
        self._comfy_proc: Optional[subprocess.Popen[Any]] = None
        self._models_warmed: bool = False
        self._location: str = "unloaded"  # unloaded | vram | ram
        self._probe_cache: Optional[tuple[float, Dict[str, Any]]] = None
        self._probe_ttl: float = 1.5
        self._last_comfy_alive: bool = False
        vram_manager.register_model(
            model_id="minimax_h3",
            loader=self.preload,
            unloader=self.unload,
            ram_loader=self.load_to_ram,
            ram_unloader=self.unload_ram,
            state_probe=self.probe_state,
        )
        vram_manager.register_subservice("comfyui", self.service_status)

    def _invalidate_probe_cache(self) -> None:
        self._probe_cache = None

    def service_status(self) -> str:
        """返回无头 ComfyUI 子服务运行状态：running | busy | stopped。"""
        proc_alive = self._comfy_proc is not None and self._comfy_proc.poll() is None
        if proc_alive:
            return "running" if self._last_comfy_alive else "busy"
        return "running" if self._last_comfy_alive else "stopped"

    def _get_comfy_system_stats(self) -> Optional[Dict[str, Any]]:
        """查询 ComfyUI /system_stats 实时运行与显存占用数据。"""
        try:
            resp = requests.get(f"{settings.comfy_url}/system_stats", timeout=2)
            if resp.status_code == 200:
                data = resp.json()
                return data if isinstance(data, dict) else None
        except requests.RequestException:
            pass
        return None

    @staticmethod
    def _extract_comfy_vram_gb(stats: Optional[Dict[str, Any]]) -> tuple[float, float]:
        """从 ComfyUI /system_stats 提取 (torch已分配显存GB, 设备总显存GB)。"""
        if not stats:
            return 0.0, 0.0
        devices = stats.get("devices")
        if not isinstance(devices, list) or not devices:
            return 0.0, 0.0
        dev = devices[0] if isinstance(devices[0], dict) else {}
        torch_total = float(dev.get("torch_vram_total") or 0)
        vram_total = float(dev.get("vram_total") or 0)
        vram_free = float(dev.get("vram_free") or 0)
        used_b = torch_total if torch_total > 0 else max(0.0, vram_total - vram_free)
        return round(used_b / (1024**3), 2), round(vram_total / (1024**3), 2)

    def probe_state(self, force: bool = False) -> Dict[str, Any]:
        """
        真实探测 ComfyUI 进程存活与 MiniMax-H3 权重物理位置：
        - 带 1.5s 防重微缓存，避免 health 与 models 并行请求双打 /system_stats；
        - 严格区分“子进程已退出”与“子进程存活但推理高峰 /system_stats 瞬时超时”，
          绝不在进程存活时误清 _comfy_proc 句柄导致僵尸进程或状态跳变。
        """
        now = time.monotonic()
        if not force and self._probe_cache is not None and (now - self._probe_cache[0]) < self._probe_ttl:
            return dict(self._probe_cache[1])

        proc_alive = self._comfy_proc is not None and self._comfy_proc.poll() is None
        proc_dead = self._comfy_proc is not None and self._comfy_proc.poll() is not None

        if proc_dead:
            self._comfy_proc = None
            self._models_warmed = False
            self._location = "unloaded"
            self._last_comfy_alive = False
            res = {"in_vram": False, "in_ram": False, "device_detail": "unloaded"}
            self._probe_cache = (now, res)
            return dict(res)

        if self._location == "unloaded" and not proc_alive:
            self._last_comfy_alive = False
            res = {"in_vram": False, "in_ram": False, "device_detail": "unloaded"}
            self._probe_cache = (now, res)
            return dict(res)

        stats = self._get_comfy_system_stats()
        if stats is None:
            self._last_comfy_alive = False
            if proc_alive:
                # 进程仍在运行（如重度 VAEDecode 瞬时阻塞 HTTP），保留句柄与当前状态并如实标记 busy
                if self._location == "vram" and self._models_warmed:
                    res = {"in_vram": True, "in_ram": False, "device_detail": "comfyui:busy(vram)"}
                elif self._location == "ram" and self._models_warmed:
                    res = {"in_vram": False, "in_ram": True, "device_detail": "comfyui:busy(ram)"}
                else:
                    res = {"in_vram": False, "in_ram": False, "device_detail": "comfyui:starting"}
                self._probe_cache = (now, res)
                return dict(res)
            self._models_warmed = False
            self._location = "unloaded"
            res = {"in_vram": False, "in_ram": False, "device_detail": "unloaded"}
            self._probe_cache = (now, res)
            return dict(res)

        self._last_comfy_alive = True
        if not self._models_warmed:
            res = {"in_vram": False, "in_ram": False, "device_detail": "comfyui:idle"}
            self._probe_cache = (now, res)
            return dict(res)

        comfy_vram_gb, dev_total_gb = self._extract_comfy_vram_gb(stats)
        if self._location == "vram":
            # 有独立显卡且 ComfyUI 实际持有的模型显存低于 3.0 GB 时，说明主 UNET 已被 ComfyUI 移回 CPU RAM 缓存
            if dev_total_gb > 0 and comfy_vram_gb < 3.0:
                self._location = "ram"
                res = {
                    "in_vram": False,
                    "in_ram": True,
                    "device_detail": f"comfyui:ram_cache (vram {comfy_vram_gb:.1f}G)",
                }
            else:
                detail = f"comfyui:vram ({comfy_vram_gb:.1f}G)" if comfy_vram_gb > 0 else "comfyui:vram"
                res = {"in_vram": True, "in_ram": False, "device_detail": detail}
        elif self._location == "ram":
            res = {"in_vram": False, "in_ram": True, "device_detail": "comfyui:ram_cache"}
        else:
            res = {"in_vram": False, "in_ram": False, "device_detail": "comfyui:idle"}

        self._probe_cache = (now, res)
        return dict(res)

    def _is_comfy_alive(self) -> bool:
        return self._get_comfy_system_stats() is not None

    def ensure_comfy_running(self) -> None:
        """确保无头 ComfyUI 服务运行在 127.0.0.1:8188（大显存卡自动启用 --highvram 防卸载）。"""
        if self._is_comfy_alive():
            return

        if not settings.comfy_dir.exists():
            raise GatewayError(
                code="comfy_not_installed",
                message=f"未检测到 ComfyUI 目录: {settings.comfy_dir}",
                status_code=503,
            )

        if self._comfy_proc is None or self._comfy_proc.poll() is not None:
            log_path = settings.comfy_log_path
            try:
                log_path.parent.mkdir(parents=True, exist_ok=True)
                log_f = open(log_path, "a", encoding="utf-8")
            except OSError:
                log_f = open("/tmp/comfyui.log", "a", encoding="utf-8")

            cmd = [
                "python3",
                "main.py",
                "--listen",
                "127.0.0.1",
                "--port",
                "8188",
                "--disable-auto-launch",
            ]
            # 仅在 >=36GB 大显存卡（A100 40G/80G、G4 96G）上启用 --highvram 强制常驻显存；
            # 22.5GB L4 必须保留智能显存调度，避免 124 帧 VAEDecode 峰值阶段爆 CUDA OOM。
            gpu = vram_manager.get_gpu_stats(force=False)
            if gpu.get("cuda_available") and float(gpu.get("vram_total_gb") or 0) >= 36.0:
                cmd.append("--highvram")
                logger.info("检测到高显存 GPU (%.1fGB)，为 ComfyUI 自动启用 --highvram 常驻模式", gpu["vram_total_gb"])

            self._comfy_proc = subprocess.Popen(
                cmd,
                cwd=str(settings.comfy_dir),
                stdout=log_f,
                stderr=subprocess.STDOUT,
            )

        for _ in range(60):
            if self._is_comfy_alive():
                return
            time.sleep(2)

        raise GatewayError(
            code="comfy_start_timeout",
            message="无头 ComfyUI 引擎启动超时，请检查日志",
            status_code=503,
        )

    def _ensure_model_symlinks(self) -> None:
        """确保 ComfyUI/models 下软链接严格指向本地高速 SSD 缓存目录（未拉取到本地磁盘时直接拦截）。"""
        if not settings.comfy_dir.exists():
            return
        base_dir = disk_sync_manager.resolve_local_model_dir("minimax_h3")
        for folder in ("diffusion_models", "text_encoders", "vae", "loras"):
            src_dir = base_dir / folder
            if not src_dir.is_dir():
                continue
            dst_dir = settings.comfy_dir / "models" / folder
            dst_dir.mkdir(parents=True, exist_ok=True)
            for item in src_dir.iterdir():
                if not item.is_file():
                    continue
                link_path = dst_dir / item.name
                try:
                    if link_path.is_symlink():
                        if link_path.resolve() == item.resolve():
                            continue
                        link_path.unlink()
                    elif link_path.exists():
                        continue
                    link_path.symlink_to(item)
                except OSError as exc:
                    logger.warning("创建 ComfyUI 软链接失败 %s: %s", link_path, exc)

    def _warmup_models_in_comfy(self) -> None:
        """向本地 ComfyUI 提交极小 256x256·5帧·1步 热身工作流，真正将 21GB 主权重与编码器加载进显存/内存。"""
        wf: Dict[str, Any] = {
            "1": {
                "class_type": "UNETLoader",
                "inputs": {
                    "unet_name": settings.minimax_unet_file,
                    "weight_dtype": "default",
                },
            },
            "2": {
                "class_type": "LoraLoaderModelOnly",
                "inputs": {
                    "model": ["1", 0],
                    "lora_name": settings.minimax_turbo_lora_file,
                    "strength_model": 1.0,
                },
            },
            "3": {
                "class_type": "CLIPLoader",
                "inputs": {
                    "clip_name": settings.minimax_clip_file,
                    "type": "minimax",
                    "device": "default",
                },
            },
            "4": {
                "class_type": "VAELoader",
                "inputs": {"vae_name": settings.minimax_video_vae_file},
            },
            "6": {
                "class_type": "MiniMaxH3ImageToVideo",
                "inputs": {
                    "clip": ["3", 0],
                    "vae": ["4", 0],
                    "prompt": "warmup",
                    "width": 256,
                    "height": 256,
                    "length": 5,
                },
            },
            "7": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "euler"}},
            "8": {
                "class_type": "BasicScheduler",
                "inputs": {"model": ["2", 0], "scheduler": "simple", "steps": 1, "denoise": 1.0},
            },
            "9": {
                "class_type": "BasicGuider",
                "inputs": {"model": ["2", 0], "conditioning": ["6", 0]},
            },
            "10": {"class_type": "RandomNoise", "inputs": {"noise_seed": 0}},
            "11": {
                "class_type": "SamplerCustomAdvanced",
                "inputs": {
                    "noise": ["10", 0],
                    "guider": ["9", 0],
                    "sampler": ["7", 0],
                    "sigmas": ["8", 0],
                    "latent_image": ["6", 1],
                },
            },
            "12": {
                "class_type": "VAEDecode",
                "inputs": {"samples": ["11", 0], "vae": ["4", 0]},
            },
            "13": {"class_type": "PreviewImage", "inputs": {"images": ["12", 0]}},
        }

        resp = requests.post(f"{settings.comfy_url}/prompt", json={"prompt": wf}, timeout=30)
        if resp.status_code != 200:
            raise GatewayError(
                code="comfy_warmup_failed",
                message=f"MiniMax-H3 预热加载提交失败: {resp.text[:400]}",
                status_code=500,
            )
        prompt_id = resp.json()["prompt_id"]
        deadline = time.monotonic() + 600
        while True:
            if time.monotonic() > deadline:
                raise GatewayError(
                    code="comfy_warmup_timeout",
                    message="MiniMax-H3 权重预热加载超时（>600s）",
                    status_code=504,
                )
            if self._comfy_proc is not None and self._comfy_proc.poll() is not None:
                self._comfy_proc = None
                self._models_warmed = False
                raise GatewayError(
                    code="comfy_crashed",
                    message="ComfyUI 进程在加载 MiniMax-H3 时异常退出，请查看 comfyui.log",
                    status_code=500,
                )
            time.sleep(2)
            try:
                hist_resp = requests.get(f"{settings.comfy_url}/history/{prompt_id}", timeout=10)
            except requests.RequestException:
                continue
            if hist_resp.status_code != 200:
                continue
            hist = hist_resp.json()
            if prompt_id in hist:
                status_info = hist[prompt_id].get("status", {})
                if status_info.get("status_str") == "error":
                    raise GatewayError(
                        code="comfy_warmup_error",
                        message=f"MiniMax-H3 加载权重失败: {status_info.get('messages')}",
                        status_code=500,
                    )
                self._models_warmed = True
                self._location = "vram"
                logger.info("MiniMax-H3 权重已真实加载至 ComfyUI 显存/内存缓存")
                return

    def _interrupt_comfy(self, prompt_id: Optional[str] = None) -> None:
        """向本地 ComfyUI 发送即时中断指令并移除排队中的 prompt。"""
        try:
            if prompt_id:
                requests.post(
                    f"{settings.comfy_url}/queue",
                    json={"delete": [prompt_id]},
                    timeout=5,
                )
            requests.post(f"{settings.comfy_url}/interrupt", timeout=5)
        except requests.RequestException as exc:
            logger.warning("向 ComfyUI 发送 /interrupt 失败: %s", exc)

    def ensure_ready_only(self, update_stage: bool = True) -> None:
        """仅确保本地 SSD 权重、软链接与无头 ComfyUI 引擎就绪。"""
        self._ensure_model_symlinks()
        if not self._is_comfy_alive():
            if update_stage:
                vram_manager.set_stage("启动无头 ComfyUI 引擎", progress_pct=20.0)
            self.ensure_comfy_running()

    def preload(self) -> None:
        """从系统内存将 MiniMax-H3 激活迁入 GPU 显存（须先完成入驻内存）。"""
        if not self._models_warmed and self._location != "ram":
            raise GatewayError(
                code="ram_required",
                message="MiniMax-H3 尚未入驻系统内存，请先点击「入驻内存」",
                status_code=409,
            )
        self.ensure_ready_only()
        if self._location != "vram":
            vram_manager.set_stage("从内存缓存迁入 GPU 显存", progress_pct=55.0)
            self._warmup_models_in_comfy()
        self._location = "vram"
        self._invalidate_probe_cache()
        vram_manager.set_stage("MiniMax-H3 显存就绪", progress_pct=96.0)

    def unload(self) -> None:
        """通知 ComfyUI 释放全部已加载 GPU 模型与显存缓存（保留 ComfyUI 引擎进程待命）。"""
        self._models_warmed = False
        self._location = "unloaded"
        self._invalidate_probe_cache()
        if not self._is_comfy_alive():
            return
        try:
            requests.post(
                f"{settings.comfy_url}/free",
                json={"unload_models": True, "free_memory": True},
                timeout=15,
            )
            time.sleep(0.8)
        except requests.RequestException as exc:
            logger.warning("调用 ComfyUI /free 失败: %s", exc)

    def load_to_ram(self) -> None:
        """将 MiniMax-H3 从本地高速磁盘预热读入 ComfyUI 后撤出显存，保留在系统内存 (RAM) 缓存中。"""
        self.ensure_ready_only()
        if not self._models_warmed:
            gpu = vram_manager.get_gpu_stats(force=True)
            if gpu.get("cuda_available") and float(gpu.get("vram_total_gb") or 0) > 0:
                free_v = float(gpu.get("vram_free_gb") or 0)
                if free_v < 10.0:
                    raise GatewayError(
                        code="vram_insufficient_for_comfy_warmup",
                        message=(
                            f"ComfyUI 初始化 MiniMax-H3 内存缓存需短暂 ~10 GB 显存工作区（当前仅余 {free_v:.1f} GB）。"
                            "请先将部分显存模型手动「退回内存」腾出临时空间后再入驻内存"
                        ),
                        status_code=409,
                    )
            vram_manager.set_stage("从本地磁盘加载 MiniMax-H3 权重至 ComfyUI", progress_pct=45.0)
            self._warmup_models_in_comfy()
        if self._is_comfy_alive():
            vram_manager.set_stage("撤出 GPU 显存并保留系统内存缓存", progress_pct=82.0)
            try:
                requests.post(
                    f"{settings.comfy_url}/free",
                    json={"unload_models": True, "free_memory": False},
                    timeout=15,
                )
                time.sleep(1.2)
            except requests.RequestException as exc:
                logger.warning("ComfyUI 撤回系统内存失败: %s", exc)
        self._location = "ram"
        self._invalidate_probe_cache()
        vram_manager.set_stage("MiniMax-H3 内存就绪", progress_pct=96.0)
        logger.info("MiniMax-H3 已常驻系统内存缓存，GPU 显存已清空")

    def unload_ram(self) -> None:
        """释放 ComfyUI 显存并终止无头 ComfyUI 进程，100% 归还系统内存 (RAM)。"""
        self.unload()
        proc = self._comfy_proc
        self._comfy_proc = None
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=8)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
            logger.info("无头 ComfyUI 进程已终止，系统内存已彻底归还")
        self._location = "unloaded"
        self._last_comfy_alive = False
        self._invalidate_probe_cache()
        free_ram_memory()

    def _get_node_inputs(self, node_name: str) -> Dict[str, Any]:
        """动态查询 ComfyUI 节点 Schema，兼容不同版本节点的可选输入。"""
        try:
            resp = requests.get(f"{settings.comfy_url}/object_info/{node_name}", timeout=10)
            if resp.status_code != 200:
                return {}
            info = resp.json().get(node_name, {}).get("input", {})
            return {**info.get("required", {}), **info.get("optional", {})}
        except requests.RequestException:
            return {}

    def _resolve_output_video(
        self, hist_entry: Dict[str, Any], task_id: str
    ) -> Optional[str]:
        """优先从 ComfyUI history outputs 精确提取产物路径，回退至 output 目录 glob 检索。"""
        outputs = hist_entry.get("outputs") or {}
        if isinstance(outputs, dict):
            for node_out in outputs.values():
                if not isinstance(node_out, dict):
                    continue
                for key in ("videos", "gifs", "images"):
                    items = node_out.get(key)
                    if not isinstance(items, list):
                        continue
                    for item in items:
                        if not isinstance(item, dict) or not item.get("filename"):
                            continue
                        sub = item.get("subfolder") or ""
                        cand = settings.comfy_dir / "output" / sub / item["filename"]
                        if cand.exists() and cand.is_file():
                            return str(cand)
        matches = sorted(glob.glob(f"{settings.comfy_dir}/output/h3_{task_id}*"))
        return matches[-1] if matches else None

    def _stage_comfy_image(self, src_path: str, dst_name: str) -> str:
        input_dir = settings.comfy_dir / "input"
        input_dir.mkdir(parents=True, exist_ok=True)
        dst_path = input_dir / dst_name
        with Image.open(src_path) as img:
            img.convert("RGB").save(dst_path, format="PNG")
        return str(dst_path)

    def _transcode_if_needed(
        self, src_video: str, target_format: str, task_id: str, enable_audio: bool
    ) -> str:
        """确保最终输出视频严格匹配用户请求的 mp4 或 webm 格式。"""
        settings.ensure_runtime_dirs()
        src_ext = Path(src_video).suffix.lower().lstrip(".")
        target_name = f"minimax_h3_{task_id}.{target_format}"
        dst_path = settings.output_dir / target_name

        if src_ext == target_format:
            shutil.copy2(src_video, dst_path)
            return target_name

        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            fallback_name = f"minimax_h3_{task_id}.{src_ext or 'mp4'}"
            shutil.copy2(src_video, settings.output_dir / fallback_name)
            return fallback_name

        if target_format == "webm":
            cmd = [
                ffmpeg,
                "-y",
                "-i",
                src_video,
                "-c:v",
                "libvpx-vp9",
                "-crf",
                "28",
                "-b:v",
                "0",
            ]
            if enable_audio:
                cmd += ["-c:a", "libopus", "-b:a", "128k"]
            else:
                cmd += ["-an"]
            cmd.append(str(dst_path))
        else:
            cmd = [
                ffmpeg,
                "-y",
                "-i",
                src_video,
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
            ]
            if enable_audio:
                cmd += ["-c:a", "aac", "-b:a", "192k"]
            else:
                cmd += ["-an"]
            cmd.append(str(dst_path))

        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        if proc.returncode != 0 or not dst_path.exists():
            raise GatewayError(
                code="video_transcode_failed",
                message=f"视频格式转码为 {target_format} 失败: {proc.stderr[-400:]}",
                status_code=500,
            )
        return target_name

    def generate(
        self,
        task_id: str,
        req: MiniMaxH3Request,
        base_url: str,
        first_frame_file: Optional[str] = None,
        last_frame_file: Optional[str] = None,
    ) -> Dict[str, Any]:
        """构建完整 MiniMax-H3 工作流并提交至本地无头 ComfyUI 执行。"""
        t0 = time.perf_counter()
        temp_files: List[Optional[str]] = [first_frame_file, last_frame_file]
        staged_comfy_files: List[Optional[str]] = []

        try:
            first_src = first_frame_file
            if first_src is None and req.first_frame:
                first_src = resolve_media_source(req.first_frame, ".png")
                temp_files.append(first_src)

            last_src = last_frame_file
            if last_src is None and req.last_frame:
                last_src = resolve_media_source(req.last_frame, ".png")
                temp_files.append(last_src)

            width = req.resolved_width()
            height = req.resolved_height()
            frame_length = req.resolved_frame_length()
            steps = req.resolved_steps()
            seed = req.seed if req.seed is not None else int(time.time() * 1000) % (2**48)

            mode_desc = "首尾帧过渡" if (first_src and last_src) else ("首帧图生视频" if first_src else "纯文生视频")
            task_manager.add_event(
                task_id,
                "解析参数",
                f"{mode_desc} · {width}×{height} · {frame_length} 帧 ({req.fps}fps) · {steps} 步 · seed={seed}",
            )

            with vram_manager.acquire("minimax_h3", auto_load=False, task_id=task_id):
                task_manager.check_cancelled(task_id)
                task_manager.add_event(task_id, "引擎就绪", "已获得 GPU 调度权，检查模型缓存软链接与本地 ComfyUI 服务")
                self.ensure_ready_only(update_stage=False)
                vram_manager.set_stage(f"视频生成推理中 ({width}×{height} · {steps} 步)", progress_pct=None)
                h3_node_inputs = self._get_node_inputs("MiniMaxH3ImageToVideo")
                cv_node_inputs = self._get_node_inputs("CreateVideo")
                sv_node_inputs = self._get_node_inputs("SaveVideo")

                wf: Dict[str, Any] = {
                    "1": {
                        "class_type": "UNETLoader",
                        "inputs": {
                            "unet_name": settings.minimax_unet_file,
                            "weight_dtype": "default",
                        },
                    },
                    "3": {
                        "class_type": "CLIPLoader",
                        "inputs": {
                            "clip_name": settings.minimax_clip_file,
                            "type": "minimax",
                            "device": "default",
                        },
                    },
                    "4": {
                        "class_type": "VAELoader",
                        "inputs": {"vae_name": settings.minimax_video_vae_file},
                    },
                }

                model_ref: List[Any] = ["1", 0]
                if req.use_turbo_lora and req.lora_strength > 0:
                    wf["2"] = {
                        "class_type": "LoraLoaderModelOnly",
                        "inputs": {
                            "model": ["1", 0],
                            "lora_name": settings.minimax_turbo_lora_file,
                            "strength_model": float(req.lora_strength),
                        },
                    }
                    model_ref = ["2", 0]

                h3_inputs: Dict[str, Any] = {
                    "clip": ["3", 0],
                    "vae": ["4", 0],
                    "prompt": req.prompt,
                    "width": width,
                    "height": height,
                    "length": frame_length,
                }

                if first_src:
                    fname_first = f"h3_{task_id}_first.png"
                    staged_comfy_files.append(self._stage_comfy_image(first_src, fname_first))
                    wf["13"] = {"class_type": "LoadImage", "inputs": {"image": fname_first}}
                    h3_inputs["first_frame"] = ["13", 0]

                if last_src:
                    if h3_node_inputs and "last_frame" not in h3_node_inputs:
                        raise GatewayError(
                            code="unsupported_node_input",
                            message="当前 ComfyUI 版本的 MiniMaxH3ImageToVideo 节点不支持 last_frame 参数，请升级 ComfyUI",
                            status_code=400,
                        )
                    fname_last = f"h3_{task_id}_last.png"
                    staged_comfy_files.append(self._stage_comfy_image(last_src, fname_last))
                    wf["17"] = {"class_type": "LoadImage", "inputs": {"image": fname_last}}
                    h3_inputs["last_frame"] = ["17", 0]

                wf["6"] = {"class_type": "MiniMaxH3ImageToVideo", "inputs": h3_inputs}
                wf["7"] = {
                    "class_type": "KSamplerSelect",
                    "inputs": {"sampler_name": req.sampler_name},
                }
                wf["8"] = {
                    "class_type": "BasicScheduler",
                    "inputs": {
                        "model": model_ref,
                        "scheduler": req.scheduler,
                        "steps": steps,
                        "denoise": float(req.denoise),
                    },
                }
                wf["9"] = {
                    "class_type": "BasicGuider",
                    "inputs": {"model": model_ref, "conditioning": ["6", 0]},
                }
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
                wf["12"] = {
                    "class_type": "VAEDecode",
                    "inputs": {"samples": ["11", 0], "vae": ["4", 0]},
                }

                cv_inputs: Dict[str, Any] = {"images": ["12", 0], "fps": float(req.fps)}
                if req.enable_audio:
                    wf["5"] = {
                        "class_type": "VAELoader",
                        "inputs": {"vae_name": settings.minimax_audio_vae_file},
                    }
                    wf["14"] = {
                        "class_type": "VAEDecodeAudio",
                        "inputs": {"samples": ["11", 0], "vae": ["5", 0]},
                    }
                    if not cv_node_inputs or "audio" in cv_node_inputs:
                        cv_inputs["audio"] = ["14", 0]

                wf["15"] = {"class_type": "CreateVideo", "inputs": cv_inputs}

                sv_inputs: Dict[str, Any] = {
                    "video": ["15", 0],
                    "filename_prefix": f"h3_{task_id}",
                }
                if "format" in sv_node_inputs:
                    fmt_choices = sv_node_inputs["format"][0] if isinstance(sv_node_inputs["format"], list) else []
                    if isinstance(fmt_choices, list) and req.output_format in fmt_choices:
                        sv_inputs["format"] = req.output_format
                    else:
                        sv_inputs["format"] = "auto"
                if "codec" in sv_node_inputs:
                    sv_inputs["codec"] = "auto"

                wf["16"] = {"class_type": "SaveVideo", "inputs": sv_inputs}

                resp = requests.post(
                    f"{settings.comfy_url}/prompt",
                    json={"prompt": wf},
                    timeout=30,
                )
                if resp.status_code != 200:
                    raise GatewayError(
                        code="comfy_submit_failed",
                        message=f"ComfyUI 工作流提交失败: {resp.text[:500]}",
                        status_code=500,
                    )
                prompt_id = resp.json()["prompt_id"]
                task_manager.set_cancel_hook(task_id, lambda pid=prompt_id: self._interrupt_comfy(pid))
                task_manager.add_event(
                    task_id,
                    "提交工作流",
                    f"已向 ComfyUI 提交 {len(wf)} 节点工作流 (prompt_id={prompt_id[:10]}…) · 采样器={req.sampler_name}/{req.scheduler} · Turbo={'开' if req.use_turbo_lora else '关'} · 音频={'开' if req.enable_audio else '关'}",
                )

                deadline = time.monotonic() + settings.minimax_timeout_sec
                consecutive_err = 0
                hist_entry: Dict[str, Any] = {}
                try:
                    while True:
                        task_manager.check_cancelled(task_id)
                        if time.monotonic() > deadline:
                            self._interrupt_comfy(prompt_id)
                            raise GatewayError(
                                code="comfy_timeout",
                                message=f"MiniMax-H3 视频渲染超时（>{settings.minimax_timeout_sec}s）",
                                status_code=504,
                            )
                        if self._comfy_proc is not None and self._comfy_proc.poll() is not None:
                            self._comfy_proc = None
                            raise GatewayError(
                                code="comfy_crashed",
                                message="ComfyUI 引擎进程异常退出（可能触发显存 OOM），请查看 comfyui.log",
                                status_code=500,
                            )
                        time.sleep(1.5)
                        task_manager.check_cancelled(task_id)
                        try:
                            hist_resp = requests.get(
                                f"{settings.comfy_url}/history/{prompt_id}", timeout=10
                            )
                            consecutive_err = 0
                        except requests.RequestException as exc:
                            consecutive_err += 1
                            if consecutive_err >= 5:
                                raise GatewayError(
                                    code="comfy_unreachable",
                                    message=f"轮询 ComfyUI 连续失败: {exc}",
                                    status_code=503,
                                )
                            continue
                        if hist_resp.status_code != 200:
                            continue
                        hist = hist_resp.json()
                        if prompt_id in hist:
                            hist_entry = hist[prompt_id]
                            status_info = hist_entry.get("status", {})
                            if status_info.get("status_str") == "error":
                                task_manager.check_cancelled(task_id)
                                raise GatewayError(
                                    code="comfy_execution_error",
                                    message="ComfyUI 视频渲染失败",
                                    status_code=500,
                                    details=status_info.get("messages"),
                                )
                            break
                finally:
                    task_manager.set_cancel_hook(task_id, None)

                src_video = self._resolve_output_video(hist_entry, task_id)
                self._models_warmed = True
                self._location = "vram"
                self._invalidate_probe_cache()
                # 立即根据 ComfyUI 真实显存占用同步状态（若 22GB 卡在 VAEDecode 阶段将 UNET 移回 RAM 缓存，如实标记）
                post_state = self.probe_state(force=True)
                if post_state["in_ram"] and not post_state["in_vram"]:
                    task_manager.add_event(
                        task_id,
                        "显存保护",
                        f"视频解码峰值期间 ComfyUI 已自动将主权重移回系统内存缓存（{post_state['device_detail']}），下次生成可直接从内存秒回显存，免重读云盘",
                        status="info",
                    )
                if not src_video:
                    raise GatewayError(
                        code="video_output_missing",
                        message="ComfyUI 执行完成但未找到输出视频文件",
                        status_code=500,
                    )
                task_manager.add_event(
                    task_id,
                    "封装视频",
                    f"ComfyUI 渲染完成，正在校验并输出 {req.output_format.upper()} 视频文件",
                )
                final_name = self._transcode_if_needed(
                    src_video=src_video,
                    target_format=req.output_format,
                    task_id=task_id,
                    enable_audio=req.enable_audio,
                )

            elapsed = round(time.perf_counter() - t0, 2)
            return {
                "model": "minimax_h3",
                "filename": final_name,
                "url": build_file_url(base_url, final_name),
                "width": width,
                "height": height,
                "frame_length": frame_length,
                "fps": float(req.fps),
                "duration_sec": round(frame_length / float(req.fps), 2),
                "steps": steps,
                "sampler_name": req.sampler_name,
                "scheduler": req.scheduler,
                "seed": seed,
                "use_turbo_lora": req.use_turbo_lora,
                "enable_audio": req.enable_audio,
                "output_format": Path(final_name).suffix.lstrip("."),
                "elapsed_sec": elapsed,
            }
        finally:
            cleanup_temp_files(temp_files)
            cleanup_temp_files(staged_comfy_files)


minimax_h3_service = MiniMaxH3Service()

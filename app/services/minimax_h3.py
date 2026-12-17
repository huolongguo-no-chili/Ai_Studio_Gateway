"""Comfy-Org/MiniMax-H3 视频生成服务（通过本地无头 ComfyUI 127.0.0.1:8188 驱动）。"""

from __future__ import annotations

import json
import secrets
import sys
import uuid
from app.core.engine_process import run_media_command
from app.core.local_access import child_environment
import logging
import os
import shutil
import subprocess
import time
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests
from PIL import Image

from app.auth import build_file_url
from app.workers.owned_process import owned_command

from app.config import settings
from app.core.media import cleanup_temp_files, resolve_media_source
from app.core.model_cache import disk_sync_manager
from app.core.task_manager import task_manager
from app.core.vram_manager import vram_manager
from app.errors import GatewayError
from app.schemas.minimax_h3 import MiniMaxH3Request

logger = logging.getLogger("gateway.service.minimax_h3")

# MiniMax-H3 5 件套常驻权重合计 ~42.94 GiB（另需推理激活显存），
# 仅在 >=48 GiB 大显存卡（A100 80G / H100 80G / G4 96G）上启用 --highvram 全量常驻；
# L4 (22.5G) 与 A100-40GB 统一走受管显存模式 (AI_STUDIO_H3_COMPACT=1 / comfyui:managed_vram) 防 OOM。
MINIMAX_H3_FULL_VRAM_GB = 48.0


class MiniMaxH3Service:
    """MiniMax-H3 无头 ComfyUI 工作流编排与生命周期管理。"""

    def __init__(self) -> None:
        self._comfy_proc: Optional[subprocess.Popen[Any]] = None
        self._token = secrets.token_urlsafe(32)
        vram_manager.register_model(
            model_id="minimax_h3",
            loader=self.preload,
            unloader=self.unload,
            ram_loader=self.load_to_ram,
            ram_unloader=self.unload_ram,
            state_probe=self.probe_state,
        )
        vram_manager.register_subservice("comfyui", self.service_status)

    def service_status(self):
        return "running" if self._comfy_proc and self._comfy_proc.poll() is None else "stopped"

    def probe_state(self, force=False):
        if self.service_status() == "stopped":
            return {"in_ram": False, "in_vram": False, "device_detail": "unloaded"}
        resp = requests.get(settings.comfy_url + "/gateway/residency", headers=self._headers(), timeout=3)
        resp.raise_for_status()
        return resp.json()

    def _headers(self):
        return {"X-Gateway-Owner": self._token}

    def _is_comfy_alive(self):
        try:
            return requests.get(settings.comfy_url + "/system_stats", timeout=2).ok
        except requests.RequestException:
            return False

    def ensure_comfy_running(self) -> None:
        """确保无头 ComfyUI 服务运行在 127.0.0.1:8188（大显存卡自动启用 --highvram 防卸载）。"""
        if self._is_comfy_alive():
            if self.service_status() == "stopped":
                raise GatewayError("comfy_port_in_use", "8188 端口已有其他实例，请核对归属", status_code=409)
            self.probe_state()
            return

        if not settings.comfy_dir.exists():
            raise GatewayError(
                code="comfy_not_installed",
                message=f"未检测到 ComfyUI 目录: {settings.comfy_dir}",
                status_code=503,
            )

        if self._comfy_proc is None or self._comfy_proc.poll() is not None:
            cmd = [
                sys.executable,
                "main.py",
                "--listen",
                "127.0.0.1",
                "--port",
                "8188",
                "--disable-auto-launch",
                "--cache-none",
                "--input-directory",
                str(settings.tmp_dir / "tasks"),
                "--output-directory",
                str(settings.tmp_dir / "tasks"),
            ]
            # 仅在 >=48GB 大显存卡（A100 80G、H100 80G、G4 96G）上启用 --highvram 强制常驻显存；
            # 22.5GB L4 与 40GB A100 物理显存不足以同时常驻 42.94 GiB 五件套，须保留受管显存调度防 OOM。
            gpu = vram_manager.get_gpu_stats(force=False)
            vram_total_gb = float(gpu.get("vram_total_gb") or 0)
            if gpu.get("cuda_available") and vram_total_gb >= MINIMAX_H3_FULL_VRAM_GB:
                cmd.append("--highvram")
                logger.info(
                    "检测到高显存 GPU (%.1fGB >= %.0fGB)，为 ComfyUI 自动启用 --highvram 常驻模式",
                    vram_total_gb,
                    MINIMAX_H3_FULL_VRAM_GB,
                )

            (settings.tmp_dir / "tasks").mkdir(parents=True, exist_ok=True)
            snapshot = disk_sync_manager.resolve_local_model_dir("minimax_h3")
            for rel in settings.model_specs["minimax_h3"].required_files:
                link = settings.comfy_dir.resolve() / "models" / rel
                if link.parent.resolve() != link.parent:
                    raise ValueError(f"Comfy 权重目录含非受管链接 {rel}")
                link.parent.mkdir(parents=True, exist_ok=True)
                if link.is_symlink():
                    # Inspect the link itself, even when its previous Drive target is offline.
                    previous = Path(os.path.abspath(link.parent / os.readlink(link)))
                    if previous == snapshot / rel:
                        continue
                    if previous != settings.minimax_h3_dir / rel:
                        raise ValueError(f"未知 Comfy 权重链接 {rel}")
                    link.unlink()
                elif link.exists():
                    raise ValueError(f"Comfy 已有同名非受管权重 {rel}")
                link.symlink_to(snapshot / rel)
            source = settings.app_root / "app/workers/comfy_residency"
            extension = settings.comfy_dir / "custom_nodes" / "ai_studio_residency"
            if not extension.exists():
                extension.symlink_to(source, target_is_directory=True)
            if extension.resolve() != source.resolve():
                raise ValueError("受管 Comfy 扩展路径不符")
            env = {
                **child_environment(),
                "AI_STUDIO_COMFY_TOKEN": self._token,
                "AI_STUDIO_H3_SNAPSHOT": str(snapshot),
                "AI_STUDIO_H3_COMPACT": "1"
                if gpu.get("cuda_available") and 0 < vram_total_gb < MINIMAX_H3_FULL_VRAM_GB
                else "0",
                "AI_STUDIO_H3_FILES": json.dumps(settings.model_specs["minimax_h3"].required_files),
            }
            log_path = settings.comfy_log_path
            try:
                log_path.parent.mkdir(parents=True, exist_ok=True)
                log_f = open(log_path, "a", encoding="utf-8")
            except OSError:
                log_f = open("/tmp/comfyui.log", "a", encoding="utf-8")

            with log_f:
                self._comfy_proc = subprocess.Popen(
                    owned_command(cmd),
                    cwd=str(settings.comfy_dir),
                    stdout=log_f,
                    env=env,
                    stderr=subprocess.STDOUT,
                )

        for _ in range(60):
            if self._comfy_proc.poll() is not None:
                raise RuntimeError("ComfyUI 提前退出，请核查日志")
            if self._is_comfy_alive():
                return
            time.sleep(2)

        raise GatewayError(
            code="comfy_start_timeout",
            message="无头 ComfyUI 引擎启动超时，请检查日志",
            status_code=503,
        )

    def _migrate(self, target):
        if not vram_manager.allow_cold_ram and self.service_status() == "stopped":
            raise GatewayError("residency_lost", "ComfyUI 实例已退出，请手动重新入驻内存", status_code=409)
        self.ensure_comfy_running()
        vram_manager.set_stage("ComfyUI 正在加载组件" if target == "ram" else "ComfyUI 正在迁移组件")
        try:
            resp = requests.post(
                settings.comfy_url + "/gateway/residency",
                headers=self._headers(),
                json={"target": target, "allow_cold": vram_manager.allow_cold_ram},
                timeout=(4, 1800),
            )
            if not resp.ok:
                raise GatewayError("comfy_residency_failed", resp.text[:600], status_code=409)
        except requests.RequestException:
            # Keep the lease while a received migration could still be running.
            while self.service_status() == "running":
                try:
                    if self.probe_state().get("device_detail") != "transition":
                        break
                except requests.RequestException:
                    pass
                time.sleep(0.5)
            raise

    def preload(self):
        self._migrate("vram")

    def load_to_ram(self):
        self._migrate("ram")

    def stop_owned_process(self):
        proc = self._comfy_proc
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        self._comfy_proc = None

    def _release_weights_keep_comfy(self):
        """释放 ComfyUI 进程内驻留的 H3 权重与显存/内存，但保留空载热进程免下次冷启动。"""
        if self.service_status() == "stopped":
            return
        vram_manager.set_stage("释放 ComfyUI 驻留权重")
        try:
            resp = requests.post(
                settings.comfy_url + "/gateway/residency",
                headers=self._headers(),
                json={"target": "unloaded", "allow_cold": False},
                timeout=(4, 120),
            )
            if resp.ok:
                return
        except requests.RequestException:
            pass
        # 仅当进程失联或内部卸载异常时才兜底重启/终止子进程
        self.stop_owned_process()

    def unload(self):
        self._release_weights_keep_comfy()

    def unload_ram(self):
        self._release_weights_keep_comfy()

    def _interrupt_comfy(self, prompt_id):
        if not prompt_id or self.service_status() == "stopped":
            return
        requests.post(
            settings.comfy_url + "/queue", json={"delete": [prompt_id]}, timeout=4
        ).raise_for_status()
        requests.post(
            settings.comfy_url + "/interrupt", json={"prompt_id": prompt_id}, timeout=4
        ).raise_for_status()

    def _await_stop(self, prompt_id, interrupt):
        while self.service_status() == "running":
            try:
                interrupt()
                resp = requests.get(settings.comfy_url + "/queue", timeout=4)
                resp.raise_for_status()
                queue = resp.json()
                if not any(
                    item[1] == prompt_id for key in ("queue_running", "queue_pending") for item in queue[key]
                ):
                    return
            except requests.RequestException:
                pass
            vram_manager.set_stage("等待 ComfyUI 确认目标工作流已停止")
            time.sleep(0.5)

    def _render(self, wf, task_id):
        import websocket

        client_id = str(uuid.uuid4())
        prompt_id = str(uuid.uuid4())
        ws = None
        stop_lock = threading.Lock()
        signalled = False

        def interrupt():
            nonlocal signalled
            with stop_lock:
                if not signalled:
                    self._interrupt_comfy(prompt_id)
                    signalled = True

        try:
            try:
                ws = websocket.create_connection(
                    settings.comfy_url.replace("http://", "ws://") + "/ws?clientId=" + client_id,
                    timeout=2,
                    suppress_origin=True,
                )
                ws.settimeout(0.4)
            except (OSError, websocket.WebSocketException):
                pass
            task_manager.check_cancelled(task_id)
            response = requests.post(
                settings.comfy_url + "/prompt",
                json={"prompt": wf, "client_id": client_id, "prompt_id": prompt_id},
                timeout=30,
            )
            if not response.ok:
                raise GatewayError("comfy_submit_failed", response.text[:500], status_code=500)
            if response.json()["prompt_id"] != prompt_id:
                raise ValueError("ComfyUI 返回了不同的任务 ID")
            task_manager.set_cancel_hook(task_id, interrupt)
            task_manager.add_event(task_id, "提交工作流", f"ComfyUI prompt {prompt_id}")
            deadline = time.monotonic() + settings.minimax_timeout_sec
            poll = 0
            failures = 0
            while time.monotonic() < deadline:
                task_manager.check_cancelled(task_id)
                if self.service_status() == "stopped":
                    raise RuntimeError("ComfyUI 进程已退出")
                if ws:
                    try:
                        raw = ws.recv()
                        if isinstance(raw, str) and raw:
                            msg = json.loads(raw)
                            data = msg.get("data", {})
                            if data.get("prompt_id") == prompt_id:
                                name = wf.get(str(data.get("node")), {}).get("class_type", "工作流")
                                if msg["type"] == "progress" and data.get("max"):
                                    vram_manager.set_stage(
                                        f"{name} · {data['value']}/{data['max']} 步",
                                        100 * data["value"] / data["max"],
                                    )
                                elif msg["type"] in ("executing", "execution_cached"):
                                    vram_manager.set_stage(f"ComfyUI · {name}")
                    except websocket.WebSocketTimeoutException:
                        pass
                    except (ValueError, OSError, websocket.WebSocketException):
                        ws.close()
                        ws = None
                        vram_manager.set_stage("ComfyUI 进度通道断开，正在查询工作流历史")
                else:
                    time.sleep(0.25)
                if time.monotonic() < poll:
                    continue
                poll = time.monotonic() + 1
                try:
                    res = requests.get(settings.comfy_url + "/history/" + prompt_id, timeout=4)
                    res.raise_for_status()
                    hist = res.json().get(prompt_id)
                    failures = 0
                except requests.RequestException:
                    failures += 1
                    if failures >= 5:
                        raise
                    continue
                if hist:
                    if hist.get("status", {}).get("status_str") == "error":
                        raise GatewayError(
                            "comfy_execution_error",
                            "ComfyUI 渲染失败",
                            status_code=500,
                            details=hist["status"].get("messages"),
                        )
                    return hist
            raise GatewayError("comfy_timeout", "ComfyUI 视频渲染超时", status_code=504)
        except Exception:
            self._await_stop(prompt_id, interrupt)
            raise
        finally:
            task_manager.set_cancel_hook(task_id, None)
            if ws:
                ws.close()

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

    def _resolve_output_video(self, hist_entry: Dict[str, Any], task_id: str) -> Optional[str]:
        """优先从 ComfyUI history outputs 精确提取产物路径，回退至 output 目录 glob 检索。"""
        task_root = task_manager.output_dir(task_id).resolve()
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
                        cand = (settings.tmp_dir / "tasks" / sub / item["filename"]).resolve()
                        if (
                            cand.parent == task_root
                            and cand.name.startswith(f"h3_{task_id}")
                            and cand.is_file()
                        ):
                            return str(cand)
        matches = sorted(
            path
            for path in task_root.glob(f"h3_{task_id}*")
            if path.is_file() and path.suffix.lower() in (".mp4", ".webm", ".mov", ".mkv")
        )
        return str(matches[-1]) if matches else None

    def _stage_comfy_image(self, src_path: str, dst_name: str) -> str:
        dst_path = settings.tmp_dir / "tasks" / dst_name
        dst_path.parent.mkdir(parents=True, exist_ok=True)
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
        dst_path = task_manager.output_dir(task_id) / target_name

        if src_ext == target_format:
            shutil.copy2(src_video, dst_path)
            return target_name

        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            raise GatewayError("ffmpeg_missing", "未安装请求格式所需的 ffmpeg", status_code=503)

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

        run_media_command(cmd, task_id, 300)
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
                first_src = resolve_media_source(req.first_frame, ".png", task_id)
                temp_files.append(first_src)

            last_src = last_frame_file
            if last_src is None and req.last_frame:
                last_src = resolve_media_source(req.last_frame, ".png", task_id)
                temp_files.append(last_src)

            width = req.resolved_width()
            height = req.resolved_height()
            frame_length = req.resolved_frame_length()
            steps = req.resolved_steps()
            seed = req.seed if req.seed is not None else int(time.time() * 1000) % (2**48)

            mode_desc = (
                "首尾帧过渡" if (first_src and last_src) else ("首帧图生视频" if first_src else "纯文生视频")
            )
            task_manager.add_event(
                task_id,
                "解析参数",
                f"{mode_desc} · {width}×{height} · {frame_length} 帧 ({req.fps}fps) · {steps} 步 · seed={seed}",
            )

            with vram_manager.acquire("minimax_h3", auto_load=False, task_id=task_id):
                task_manager.check_cancelled(task_id)
                task_manager.add_event(
                    task_id, "引擎就绪", "已获得 GPU 调度权，检查模型缓存软链接与本地 ComfyUI 服务"
                )
                task_manager.check_cancelled(task_id)
                vram_manager.set_stage(f"视频生成推理中 ({width}×{height} · {steps} 步)", progress_pct=None)
                h3_node_inputs = self._get_node_inputs("MiniMaxH3ImageToVideo")
                cv_node_inputs = self._get_node_inputs("CreateVideo")
                sv_node_inputs = self._get_node_inputs("SaveVideo")

                wf = {
                    "1": {
                        "class_type": "GatewayH3Weights",
                        "inputs": {"strength": float(req.lora_strength) if req.use_turbo_lora else 0.0},
                    }
                }
                model_ref = ["1", 0]
                h3_inputs: Dict[str, Any] = {
                    "clip": ["1", 1],
                    "vae": ["1", 2],
                    "prompt": req.prompt,
                    "width": width,
                    "height": height,
                    "length": frame_length,
                }

                if first_src:
                    fname_first = f"{task_id}/first.png"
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
                    fname_last = f"{task_id}/last.png"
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
                    "inputs": {"samples": ["11", 0], "vae": ["1", 2]},
                }

                cv_inputs: Dict[str, Any] = {"images": ["12", 0], "fps": float(req.fps)}
                if req.enable_audio:
                    wf["14"] = {
                        "class_type": "VAEDecodeAudio",
                        "inputs": {"samples": ["11", 0], "vae": ["1", 3]},
                    }
                    if not cv_node_inputs or "audio" in cv_node_inputs:
                        cv_inputs["audio"] = ["14", 0]

                wf["15"] = {"class_type": "CreateVideo", "inputs": cv_inputs}

                sv_inputs: Dict[str, Any] = {
                    "video": ["15", 0],
                    "filename_prefix": f"{task_id}/h3_{task_id}",
                }
                if "format" in sv_node_inputs:
                    fmt_choices = (
                        sv_node_inputs["format"][0] if isinstance(sv_node_inputs["format"], list) else []
                    )
                    if isinstance(fmt_choices, list) and req.output_format in fmt_choices:
                        sv_inputs["format"] = req.output_format
                    else:
                        sv_inputs["format"] = "auto"
                if "codec" in sv_node_inputs:
                    sv_inputs["codec"] = "auto"

                wf["16"] = {"class_type": "SaveVideo", "inputs": sv_inputs}

                hist_entry = self._render(wf, task_id)
                src_video = self._resolve_output_video(hist_entry, task_id)
                post_state = self.probe_state()
                if not post_state["in_vram"]:
                    task_manager.add_event(
                        task_id,
                        "驻留变化",
                        f"组件位置 {post_state['device_detail']}，下次推理前请重新激活",
                        "warn",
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

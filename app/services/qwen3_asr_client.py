"""Qwen3-ASR-1.7B 与 Qwen3-ForcedAligner-0.6B 隔离 Python 3.12 常驻守护客户端。"""

from __future__ import annotations

from collections import deque
import json
import logging
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional

VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".flv", ".ts"}

from app.config import settings
from app.core.media import cleanup_temp_files, resolve_media_source
from app.core.model_cache import ensure_local_model_dir
from app.core.subtitles import group_timestamps_to_segments, render_srt, render_vtt
from app.core.task_manager import task_manager
from app.core.vram_manager import vram_manager
from app.errors import GatewayError
from app.schemas.qwen3_aligner import Qwen3AlignerRequest
from app.schemas.qwen3_asr import Qwen3ASRRequest

logger = logging.getLogger("gateway.service.qwen3_asr")


class Qwen3IsolatedClient:
    """
    通过独立 Python 3.12 虚拟环境（/content/asr_venv/bin/python）运行常驻守护进程，
    同时服务 Qwen3-ASR-1.7B 与 Qwen3-ForcedAligner-0.6B：
    - 连续同模型请求：复用热驻留守护进程，免冷加载；
    - 切换到外部大模型或手动释放显存：优雅退出守护进程，100% 归还 CUDA 上下文。
    """

    def __init__(self) -> None:
        self._proc_lock = threading.Lock()
        self._proc: Optional[subprocess.Popen[str]] = None
        self._stderr_ring: Deque[str] = deque(maxlen=200)
        self._asr_dev: Optional[str] = None
        self._aligner_dev: Optional[str] = None
        vram_manager.register_model(
            model_id="qwen3_asr",
            loader=self.preload_asr,
            unloader=self.unload_asr,
            ram_loader=self.preload_asr_ram,
            ram_unloader=self.unload_asr,
            state_probe=self.probe_asr_state,
        )
        vram_manager.register_model(
            model_id="qwen3_aligner",
            loader=self.preload_aligner,
            unloader=self.unload_aligner,
            ram_loader=self.preload_aligner_ram,
            ram_unloader=self.unload_aligner,
            state_probe=self.probe_aligner_state,
        )
        vram_manager.register_subservice("asr_daemon", self.daemon_status)

    def _is_daemon_alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def daemon_status(self) -> str:
        return "running" if self._is_daemon_alive() else "stopped"

    def probe_asr_state(self) -> Dict[str, Any]:
        """真实探测隔离守护进程是否存活及 Qwen3-ASR 所在设备。"""
        if not self._is_daemon_alive():
            self._asr_dev = None
            self._aligner_dev = None
            return {"in_vram": False, "in_ram": False, "device_detail": "unloaded"}
        if self._asr_dev == "cuda":
            return {"in_vram": True, "in_ram": False, "device_detail": "daemon:cuda"}
        if self._asr_dev == "cpu":
            return {"in_vram": False, "in_ram": True, "device_detail": "daemon:cpu"}
        return {"in_vram": False, "in_ram": False, "device_detail": "unloaded"}

    def probe_aligner_state(self) -> Dict[str, Any]:
        """真实探测隔离守护进程是否存活及 Qwen3-Aligner 所在设备。"""
        if not self._is_daemon_alive():
            self._asr_dev = None
            self._aligner_dev = None
            return {"in_vram": False, "in_ram": False, "device_detail": "unloaded"}
        if self._aligner_dev == "cuda":
            return {"in_vram": True, "in_ram": False, "device_detail": "daemon:cuda"}
        if self._aligner_dev == "cpu":
            return {"in_vram": False, "in_ram": True, "device_detail": "daemon:cpu"}
        return {"in_vram": False, "in_ram": False, "device_detail": "unloaded"}

    def _drain_stderr(self, stream: Any) -> None:
        """持续排空子进程 stderr，彻底杜绝 Linux 64KB PIPE 缓冲写满导致死锁。"""
        try:
            for line in stream:
                text = line.rstrip("\r\n")
                if text:
                    self._stderr_ring.append(text)
        except Exception:
            pass

    def _recent_stderr(self) -> str:
        return "\n".join(list(self._stderr_ring)[-40:])[-1200:]

    @staticmethod
    def _ensure_audio_wav(media_path: str, temp_files: List[Optional[str]]) -> str:
        """若上传文件为视频容器格式，自动通过 ffmpeg 提取 16kHz 单声道 WAV 送入 ASR/Aligner。"""
        ext = Path(media_path).suffix.lower()
        if ext not in VIDEO_EXTS:
            return media_path
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            return media_path
        settings.ensure_runtime_dirs()
        wav_path = str(settings.tmp_dir / f"extract_{uuid.uuid4().hex}.wav")
        proc = subprocess.run(
            [
                ffmpeg,
                "-y",
                "-i",
                media_path,
                "-vn",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-c:a",
                "pcm_s16le",
                wav_path,
            ],
            capture_output=True,
            text=True,
            timeout=180,
        )
        if proc.returncode != 0 or not Path(wav_path).exists():
            raise GatewayError(
                code="audio_extract_failed",
                message=f"从视频提取音轨失败: {proc.stderr[-400:]}",
                status_code=400,
            )
        temp_files.append(wav_path)
        return wav_path

    def _start_daemon_locked(self) -> subprocess.Popen[str]:
        if self._proc is not None and self._proc.poll() is None:
            return self._proc

        python_bin = Path(settings.asr_python)
        if not python_bin.exists():
            raise GatewayError(
                code="asr_venv_missing",
                message=f"未检测到 Qwen3-ASR 隔离虚拟环境: {settings.asr_python}",
                status_code=503,
            )

        self._stderr_ring.clear()
        proc = subprocess.Popen(
            [str(python_bin), str(settings.asr_daemon_script)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )
        if proc.stderr is not None:
            threading.Thread(
                target=self._drain_stderr,
                args=(proc.stderr,),
                daemon=True,
                name="asr-stderr-drain",
            ).start()
        assert proc.stdout is not None
        ready_line = proc.stdout.readline()
        if not ready_line:
            time.sleep(0.1)
            stderr_tail = self._recent_stderr()
            proc.kill()
            raise GatewayError(
                code="asr_daemon_start_failed",
                message=f"ASR 守护进程启动失败: {stderr_tail}",
                status_code=503,
            )
        try:
            ready_msg = json.loads(ready_line)
        except json.JSONDecodeError as exc:
            proc.kill()
            raise GatewayError(
                code="asr_daemon_protocol_error",
                message=f"ASR 守护进程握手异常: {ready_line[:300]} ({exc})",
                status_code=503,
            )
        if not ready_msg.get("ok"):
            proc.kill()
            raise GatewayError(
                code="asr_daemon_start_failed",
                message=f"ASR 守护进程初始化失败: {ready_msg.get('error')}",
                status_code=503,
            )

        self._proc = proc
        logger.info("Qwen3 隔离守护进程已启动 (PID=%s)", proc.pid)
        return proc

    def _rpc(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """向常驻守护进程发送单条 JSON-RPC 指令并读取响应。"""
        with self._proc_lock:
            proc = self._start_daemon_locked()
            assert proc.stdin is not None and proc.stdout is not None
            try:
                proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
                proc.stdin.flush()
                resp_line = proc.stdout.readline()
            except OSError as exc:
                self._terminate_locked()
                raise GatewayError(
                    code="asr_daemon_io_error",
                    message=f"ASR 守护进程通信中断: {exc}",
                    status_code=500,
                )

            if not resp_line:
                time.sleep(0.1)
                stderr_tail = self._recent_stderr()
                self._terminate_locked()
                raise GatewayError(
                    code="asr_daemon_crashed",
                    message=f"ASR 守护进程异常退出: {stderr_tail or 'no stderr'}",
                    status_code=500,
                )

            try:
                resp = json.loads(resp_line)
            except json.JSONDecodeError as exc:
                self._terminate_locked()
                raise GatewayError(
                    code="asr_daemon_protocol_error",
                    message=f"ASR 守护进程返回非法 JSON: {resp_line[:300]} ({exc})",
                    status_code=500,
                )

            if not resp.get("ok"):
                raise GatewayError(
                    code="asr_inference_error",
                    message=str(resp.get("error") or "ASR/Aligner 推理失败"),
                    status_code=500,
                    details={"traceback": resp.get("traceback")},
                )
            return resp.get("data", {})

    def _terminate_locked(self) -> None:
        proc = self._proc
        self._proc = None
        self._asr_dev = None
        self._aligner_dev = None
        if proc is None:
            return
        try:
            if proc.poll() is None and proc.stdin is not None:
                proc.stdin.write(json.dumps({"cmd": "shutdown"}) + "\n")
                proc.stdin.flush()
                proc.wait(timeout=8)
        except Exception:
            pass
        if proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            if stream:
                try:
                    stream.close()
                except Exception:
                    pass

    def stop_daemon(self) -> None:
        """优雅终止守护进程以 100% 回收独立进程的 CUDA 上下文显存。"""
        with self._proc_lock:
            self._terminate_locked()

    def unload_asr(self) -> None:
        """卸载 ASR；若 Aligner 仍常驻 RAM 则仅卸载 ASR 模块，否则直接终止守护进程回收全部内存与显存。"""
        self._asr_dev = None
        if not self._is_daemon_alive():
            return
        if self._aligner_dev is not None:
            try:
                self._rpc({"cmd": "unload", "target": "asr"})
                return
            except Exception:
                pass
        self.stop_daemon()

    def unload_aligner(self) -> None:
        """卸载 Aligner；若 ASR 仍常驻 RAM 则仅卸载 Aligner 模块，否则直接终止守护进程回收全部内存与显存。"""
        self._aligner_dev = None
        if not self._is_daemon_alive():
            return
        if self._asr_dev is not None:
            try:
                self._rpc({"cmd": "unload", "target": "aligner"})
                return
            except Exception:
                pass
        self.stop_daemon()

    @staticmethod
    def _resolve_asr_dir() -> str:
        return str(
            ensure_local_model_dir(
                "qwen3_asr",
                settings.qwen3_asr_dir,
                progress_cb=vram_manager.set_stage,
            )
        )

    @staticmethod
    def _resolve_aligner_dir() -> str:
        return str(
            ensure_local_model_dir(
                "qwen3_aligner",
                settings.qwen3_aligner_dir,
                progress_cb=vram_manager.set_stage,
            )
        )

    def preload_asr(self) -> None:
        disk = settings.check_model_disk_status("qwen3_asr")
        if not disk["disk_ready"]:
            raise GatewayError(
                code="model_not_ready",
                message="Qwen3-ASR-1.7B 模型权重未就绪",
                status_code=503,
                details=disk,
            )
        asr_dir = self._resolve_asr_dir()
        vram_manager.set_stage("加载 Qwen3-ASR 至显存")
        data = self._rpc(
            {
                "cmd": "preload_asr",
                "asr_dir": asr_dir,
                "aligner_dir": str(settings.qwen3_aligner_dir),
                "with_timestamps": False,
            }
        )
        dev = str(data.get("device") or "")
        self._asr_dev = "cuda" if dev.startswith("cuda") else "cpu"
        if self._asr_dev == "cuda" and self._aligner_dev == "cuda":
            self._aligner_dev = None

    def preload_asr_ram(self) -> None:
        disk = settings.check_model_disk_status("qwen3_asr")
        if not disk["disk_ready"]:
            raise GatewayError(
                code="model_not_ready",
                message="Qwen3-ASR-1.7B 模型权重未就绪",
                status_code=503,
                details=disk,
            )
        asr_dir = self._resolve_asr_dir()
        vram_manager.set_stage("加载 Qwen3-ASR 至系统内存")
        self._rpc(
            {
                "cmd": "preload_asr_ram",
                "asr_dir": asr_dir,
                "aligner_dir": str(settings.qwen3_aligner_dir),
                "with_timestamps": False,
            }
        )
        self._asr_dev = "cpu"

    def preload_aligner(self) -> None:
        disk = settings.check_model_disk_status("qwen3_aligner")
        if not disk["disk_ready"]:
            raise GatewayError(
                code="model_not_ready",
                message="Qwen3-ForcedAligner-0.6B 模型权重未就绪",
                status_code=503,
                details=disk,
            )
        aligner_dir = self._resolve_aligner_dir()
        vram_manager.set_stage("加载 ForcedAligner 至显存")
        data = self._rpc(
            {
                "cmd": "preload_aligner",
                "aligner_dir": aligner_dir,
            }
        )
        dev = str(data.get("device") or "")
        self._aligner_dev = "cuda" if dev.startswith("cuda") else "cpu"
        if self._aligner_dev == "cuda" and self._asr_dev == "cuda":
            self._asr_dev = None

    def preload_aligner_ram(self) -> None:
        disk = settings.check_model_disk_status("qwen3_aligner")
        if not disk["disk_ready"]:
            raise GatewayError(
                code="model_not_ready",
                message="Qwen3-ForcedAligner-0.6B 模型权重未就绪",
                status_code=503,
                details=disk,
            )
        aligner_dir = self._resolve_aligner_dir()
        vram_manager.set_stage("加载 ForcedAligner 至系统内存")
        self._rpc(
            {
                "cmd": "preload_aligner_ram",
                "aligner_dir": aligner_dir,
            }
        )
        self._aligner_dev = "cpu"

    def transcribe(
        self,
        req: Qwen3ASRRequest,
        uploaded_file: Optional[str] = None,
        task_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """执行 Qwen3-ASR-1.7B 语音识别，并按需串联 ForcedAligner 与字幕导出。"""
        t0 = time.perf_counter()
        temp_files: List[Optional[str]] = [uploaded_file]
        try:
            audio_path = uploaded_file
            if audio_path is None:
                audio_ref = req.resolve_audio_ref()
                if not audio_ref:
                    raise GatewayError(
                        code="missing_audio",
                        message="请上传音频文件或提供 audio / audio_url / audio_base64",
                        status_code=400,
                    )
                audio_path = resolve_media_source(audio_ref, ".wav")
                temp_files.append(audio_path)
            audio_path = self._ensure_audio_wav(audio_path, temp_files)

            # 请求 SRT/VTT 字幕时自动启用时间戳对齐
            need_timestamps = bool(req.with_timestamps or req.response_format in ("srt", "vtt"))
            if need_timestamps:
                aligner_disk = settings.check_model_disk_status("qwen3_aligner")
                if not aligner_disk["disk_ready"]:
                    raise GatewayError(
                        code="model_not_ready",
                        message="已启用时间戳对齐，但 Qwen3-ForcedAligner-0.6B 权重未就绪",
                        status_code=503,
                        details=aligner_disk,
                    )

            with vram_manager.acquire("qwen3_asr", auto_load=False, task_id=task_id):
                disk = settings.check_model_disk_status("qwen3_asr")
                if not disk["disk_ready"]:
                    raise GatewayError(
                        code="model_not_ready",
                        message="Qwen3-ASR-1.7B 模型权重未就绪",
                        status_code=503,
                        details=disk,
                    )
                asr_dir = self._resolve_asr_dir()
                aligner_dir = self._resolve_aligner_dir() if need_timestamps else str(settings.qwen3_aligner_dir)
                vram_manager.set_stage("语音识别推理中")
                task_manager.add_event(
                    task_id,
                    "隔离推理",
                    f"通过隔离 Python 3.12 守护进程执行 Qwen3-ASR（语种={req.language or 'auto'} · 时间戳={'开' if need_timestamps else '关'}）",
                )
                raw = self._rpc(
                    {
                        "cmd": "transcribe",
                        "audio_path": audio_path,
                        "asr_dir": asr_dir,
                        "aligner_dir": aligner_dir,
                        "language": req.language,
                        "context": req.context or "",
                        "with_timestamps": need_timestamps,
                        "max_new_tokens": req.max_new_tokens,
                        "max_inference_batch_size": req.max_inference_batch_size,
                    }
                )
                dev = str(raw.get("device") or "")
                self._asr_dev = "cuda" if dev.startswith("cuda") else "cpu"
                if self._asr_dev == "cuda" and self._aligner_dev == "cuda":
                    self._aligner_dev = None

            text = str(raw.get("text", "")).strip()
            timestamps = list(raw.get("timestamps", []))
            segments = group_timestamps_to_segments(timestamps) if timestamps else []
            srt_str = render_srt(segments, fallback_text=text) if need_timestamps else None
            vtt_str = render_vtt(segments, fallback_text=text) if need_timestamps else None
            elapsed = round(time.perf_counter() - t0, 2)

            return {
                "model": "qwen3_asr",
                "language": raw.get("language"),
                "requested_language": req.language,
                "text": text,
                "with_timestamps": need_timestamps,
                "timestamps": timestamps,
                "segments": segments,
                "srt": srt_str,
                "vtt": vtt_str,
                "elapsed_sec": elapsed,
                "meta": {
                    "max_new_tokens": req.max_new_tokens,
                    "max_inference_batch_size": req.max_inference_batch_size,
                    "effective_language_hint": raw.get("effective_language_hint"),
                    "has_context": bool(req.context and req.context.strip()),
                },
            }
        finally:
            cleanup_temp_files(temp_files)

    def align(
        self,
        req: Qwen3AlignerRequest,
        uploaded_file: Optional[str] = None,
        task_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """独立调用 Qwen3-ForcedAligner-0.6B 执行毫秒级音文强制对齐（不运行 ASR）。"""
        t0 = time.perf_counter()
        temp_files: List[Optional[str]] = [uploaded_file]
        try:
            audio_path = uploaded_file
            if audio_path is None:
                audio_ref = req.resolve_audio_ref()
                if not audio_ref:
                    raise GatewayError(
                        code="missing_audio",
                        message="请上传音频文件或提供 audio / audio_url / audio_base64",
                        status_code=400,
                    )
                audio_path = resolve_media_source(audio_ref, ".wav")
                temp_files.append(audio_path)
            audio_path = self._ensure_audio_wav(audio_path, temp_files)

            with vram_manager.acquire("qwen3_aligner", auto_load=False, task_id=task_id):
                disk = settings.check_model_disk_status("qwen3_aligner")
                if not disk["disk_ready"]:
                    raise GatewayError(
                        code="model_not_ready",
                        message="Qwen3-ForcedAligner-0.6B 模型权重未就绪",
                        status_code=503,
                        details=disk,
                    )
                aligner_dir = self._resolve_aligner_dir()
                vram_manager.set_stage("强制对齐推理中")
                task_manager.add_event(
                    task_id,
                    "隔离对齐",
                    f"通过隔离守护进程执行 ForcedAligner（语种={req.language} · 粒度={req.granularity} · 文本 {len(req.text)} 字）",
                )
                raw = self._rpc(
                    {
                        "cmd": "align",
                        "audio_path": audio_path,
                        "aligner_dir": aligner_dir,
                        "text": req.text,
                        "language": req.language,
                        "granularity": req.granularity,
                    }
                )
                dev = str(raw.get("device") or "")
                self._aligner_dev = "cuda" if dev.startswith("cuda") else "cpu"
                if self._aligner_dev == "cuda" and self._asr_dev == "cuda":
                    self._asr_dev = None

            alignments = list(raw.get("alignments", []))
            segments = group_timestamps_to_segments(alignments)
            srt_str = render_srt(segments, fallback_text=req.text)
            vtt_str = render_vtt(segments, fallback_text=req.text)
            elapsed = round(time.perf_counter() - t0, 2)

            return {
                "model": "qwen3_aligner",
                "language": req.language,
                "granularity": req.granularity,
                "text": req.text,
                "alignments": alignments,
                "segments": segments,
                "srt": srt_str,
                "vtt": vtt_str,
                "elapsed_sec": elapsed,
            }
        finally:
            cleanup_temp_files(temp_files)


qwen3_asr_client = Qwen3IsolatedClient()

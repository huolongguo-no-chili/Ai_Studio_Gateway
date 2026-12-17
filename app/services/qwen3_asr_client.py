"""Qwen3-ASR-1.7B 与 Qwen3-ForcedAligner-0.6B 隔离 Python 3.12 常驻守护客户端。"""

from __future__ import annotations

import contextlib
from collections import deque
import json
import queue
import logging
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional

VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".flv", ".ts"}

from app.workers.owned_process import owned_command

from app.config import settings
from app.core.engine_process import run_media_command
from app.core.local_access import child_environment
from app.core.media import cleanup_temp_files, resolve_media_source
from app.core.model_cache import disk_sync_manager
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
    - 普通取消只中断当前请求。确认控制通道失联时回收失效进程。
    """

    def __init__(self) -> None:
        self._proc_lock = threading.RLock()
        self._io_lock = threading.Lock()
        self._pending_lock = threading.Lock()
        self._pending = {}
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

    def _probe(self, target):
        if not self._is_daemon_alive():
            return {"in_ram": False, "in_vram": False, "device_detail": "unloaded"}
        return self._rpc({"cmd": "probe", "target": target})

    def probe_asr_state(self):
        return self._probe("asr")

    def probe_aligner_state(self):
        return self._probe("aligner")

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
    def _ensure_audio_wav(media_path: str, temp_files: List[Optional[str]], task_id=None) -> str:
        """若上传文件为视频容器格式，自动通过 ffmpeg 提取 16kHz 单声道 WAV 送入 ASR/Aligner。"""
        ext = Path(media_path).suffix.lower()
        if ext not in VIDEO_EXTS:
            return media_path
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            return media_path
        settings.ensure_runtime_dirs()
        wav_path = str(
            (task_manager.output_dir(task_id) if task_id else settings.tmp_dir)
            / f"extract_{uuid.uuid4().hex}.wav"
        )
        temp_files.append(wav_path)
        run_media_command(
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
            task_id,
            180,
        )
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
            owned_command([str(python_bin), str(settings.asr_daemon_script)]),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf8",
            env={
                **child_environment(),
                "HF_HUB_OFFLINE": "1",
                "TRANSFORMERS_OFFLINE": "1",
                "PYTHONIOENCODING": "utf-8",
            },
            bufsize=1,
        )
        if proc.stderr is not None:
            threading.Thread(
                target=self._drain_stderr,
                args=(proc.stderr,),
                daemon=True,
                name="asr-stderr-drain",
            ).start()
        ready = queue.Queue()

        def receive():
            try:
                for line in proc.stdout:
                    try:
                        msg = json.loads(line)
                    except ValueError:
                        logger.warning("隔离引擎输出了一条无效协议消息")
                        continue
                    if msg.get("event") == "ready":
                        ready.put(msg)
                        continue
                    with self._pending_lock:
                        channel = self._pending.get((proc.pid, msg.get("request_id")))
                    if channel:
                        channel.put(msg)
            finally:
                ready.put(None)
                with self._pending_lock:
                    for (pid, _), channel in self._pending.items():
                        if pid == proc.pid:
                            channel.put(None)

        threading.Thread(target=receive, daemon=True, name="asr-responses").start()
        try:
            hello = ready.get(timeout=60)
            if not hello or hello.get("protocol") != 2:
                raise RuntimeError("守护进程握手失败")
        except Exception:
            proc.kill()
            proc.wait()
            raise
        self._proc = proc
        return proc

    def _send(self, proc, payload):
        with self._io_lock:
            proc.stdin.write(json.dumps(payload, ensure_ascii=True) + chr(10))
            proc.stdin.flush()

    def _rpc(self, payload):
        rid = uuid.uuid4().hex
        tid = payload.get("task_id")
        cmd = payload["cmd"]
        with self._proc_lock:
            if not self._is_daemon_alive() and not (cmd.endswith("_ram") and vram_manager.allow_cold_ram):
                raise GatewayError("daemon_unavailable", "守护进程未运行，请手动入驻内存", status_code=409)
            proc = self._start_daemon_locked()
        channel = queue.Queue()
        key = (proc.pid, rid)
        with self._pending_lock:
            self._pending[key] = channel

        def lost_engine(reason):
            with self._proc_lock:
                if self._proc is proc:
                    self._terminate_locked()
            raise GatewayError(
                "asr_daemon_lost",
                reason + "；请重新手动入驻所需的音频模型",
                status_code=503,
                details={"affected_models": ["qwen3_asr", "qwen3_aligner"]},
            )

        try:
            try:
                self._send(proc, dict(payload, request_id=rid, allow_cold=vram_manager.allow_cold_ram))
            except OSError:
                if cmd == "probe":
                    raise
                lost_engine("隔离守护进程的控制管道已关闭")

            cancel_lock = threading.Lock()
            stop_at = None

            def cancel():
                nonlocal stop_at
                with cancel_lock:
                    if stop_at is None and proc.poll() is None:
                        stop_at = time.monotonic()
                        with contextlib.suppress(OSError):
                            self._send(proc, dict(cmd="cancel", request_id=rid))

            if tid:
                task_manager.set_cancel_hook(tid, cancel)
            deadline = time.monotonic() + (3 if cmd == "probe" else 1800)
            timed_out = False
            last_contact = time.monotonic()
            last_ping = None
            while True:
                try:
                    msg = channel.get(timeout=0.5)
                except queue.Empty:
                    if proc.poll() is not None:
                        raise RuntimeError("隔离守护进程提前退出")
                    now = time.monotonic()
                    if stop_at is not None and now - max(stop_at, last_contact) > 15:
                        if last_ping is not None and now - max(stop_at, last_contact) > 120:
                            lost_engine("取消请求后控制通道连续 120 秒无响应")
                        if last_ping is None or now - last_ping >= 10:
                            last_ping = now
                            with contextlib.suppress(OSError):
                                self._send(proc, dict(cmd="ping", request_id=rid))
                    if time.monotonic() > deadline and not timed_out:
                        if cmd == "probe":
                            raise TimeoutError("守护进程探针超时")
                        cancel()
                        timed_out = True
                        vram_manager.set_stage("守护进程超时，等待当前请求停止确认")
                    continue
                if msg is None:
                    if cmd == "probe":
                        raise RuntimeError("守护进程通信关闭")
                    lost_engine("隔离守护进程的响应管道已关闭")
                last_contact = time.monotonic()
                if msg.get("event") == "pong":
                    vram_manager.set_stage("守护进程在线，正在等待当前音频检查点")
                    continue
                if msg.get("event") == "progress":
                    deadline = last_contact + 1800
                    if tid:
                        vram_manager.set_stage(msg["stage"], msg.get("progress_pct"))
                    continue
                if timed_out:
                    raise TimeoutError("守护进程调用已超时")
                if not msg.get("ok"):
                    raise GatewayError("asr_engine_error", msg.get("error", "隔离引擎失败"), status_code=500)
                return msg["data"]
        finally:
            if tid:
                task_manager.set_cancel_hook(tid, None)
            with self._pending_lock:
                self._pending.pop(key, None)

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
                    proc.wait()
                except ProcessLookupError:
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

    def unload_asr(self):
        if self._is_daemon_alive():
            self._rpc({"cmd": "unload", "target": "asr"})
        self._asr_dev = None

    def unload_aligner(self):
        if self._is_daemon_alive():
            self._rpc({"cmd": "unload", "target": "aligner"})
        self._aligner_dev = None

    @staticmethod
    def _resolve_asr_dir() -> str:
        return str(disk_sync_manager.resolve_local_model_dir("qwen3_asr"))

    @staticmethod
    def _resolve_aligner_dir() -> str:
        return str(disk_sync_manager.resolve_local_model_dir("qwen3_aligner"))

    def preload_asr(self) -> None:
        """从守护进程系统内存将 Qwen3-ASR 迁入 GPU 显存（不干扰同进程 Aligner 状态）。"""
        if not self._is_daemon_alive() or self._asr_dev not in ("cpu", "cuda"):
            raise GatewayError(
                code="ram_required",
                message="Qwen3-ASR-1.7B 尚未入驻系统内存，请先点击「入驻内存」",
                status_code=409,
            )
        asr_dir = self._resolve_asr_dir()
        vram_manager.set_stage("从系统内存迁入 GPU 显存")
        data = self._rpc(
            {
                "cmd": "preload_asr",
                "asr_dir": asr_dir,
                "aligner_dir": "",
                "with_timestamps": False,
            }
        )
        dev = str(data.get("device") or "")
        self._asr_dev = "cuda" if dev.startswith("cuda") else "cpu"
        vram_manager.set_stage("Qwen3-ASR 显存就绪")

    def preload_asr_ram(self) -> None:
        """从本地高速 SSD 将 Qwen3-ASR 读入守护进程 CPU 内存（或从显存退回内存）。"""
        asr_dir = self._resolve_asr_dir()
        if self._is_daemon_alive() and self._asr_dev == "cuda":
            vram_manager.set_stage("将 Qwen3-ASR 从显存退回内存")
        else:
            vram_manager.set_stage("从本地磁盘加载 Qwen3-ASR 至内存")
        self._rpc(
            {
                "cmd": "preload_asr_ram",
                "asr_dir": asr_dir,
                "aligner_dir": "",
                "with_timestamps": False,
            }
        )
        self._asr_dev = "cpu"
        vram_manager.set_stage("Qwen3-ASR 内存就绪")

    def preload_aligner(self) -> None:
        """从守护进程系统内存将 ForcedAligner 迁入 GPU 显存（不干扰同进程 ASR 状态）。"""
        if not self._is_daemon_alive() or self._aligner_dev not in ("cpu", "cuda"):
            raise GatewayError(
                code="ram_required",
                message="Qwen3-ForcedAligner-0.6B 尚未入驻系统内存，请先点击「入驻内存」",
                status_code=409,
            )
        aligner_dir = self._resolve_aligner_dir()
        vram_manager.set_stage("从系统内存迁入 GPU 显存")
        data = self._rpc(
            {
                "cmd": "preload_aligner",
                "aligner_dir": aligner_dir,
            }
        )
        dev = str(data.get("device") or "")
        self._aligner_dev = "cuda" if dev.startswith("cuda") else "cpu"
        vram_manager.set_stage("ForcedAligner 显存就绪")

    def preload_aligner_ram(self) -> None:
        """从本地高速 SSD 将 ForcedAligner 读入守护进程 CPU 内存（或从显存退回内存）。"""
        aligner_dir = self._resolve_aligner_dir()
        if self._is_daemon_alive() and self._aligner_dev == "cuda":
            vram_manager.set_stage("将 ForcedAligner 从显存退回内存")
        else:
            vram_manager.set_stage("从本地磁盘加载 ForcedAligner 至内存")
        self._rpc(
            {
                "cmd": "preload_aligner_ram",
                "aligner_dir": aligner_dir,
            }
        )
        self._aligner_dev = "cpu"
        vram_manager.set_stage("ForcedAligner 内存就绪")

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
                audio_path = resolve_media_source(audio_ref, ".wav", task_id)
                temp_files.append(audio_path)
            audio_path = self._ensure_audio_wav(audio_path, temp_files, task_id)

            # 请求 SRT/VTT 字幕时自动启用时间戳对齐
            need_timestamps = bool(req.with_timestamps or req.response_format in ("srt", "vtt"))
            if need_timestamps:
                vram_manager.require_ready("qwen3_asr", {"with_timestamps": True})

            with vram_manager.acquire("qwen3_asr", auto_load=False, task_id=task_id):
                task_manager.check_cancelled(task_id)
                vram_manager.set_stage("语音识别推理中", progress_pct=None)
                task_manager.add_event(
                    task_id,
                    "隔离推理",
                    f"通过隔离 Python 3.12 守护进程执行 Qwen3-ASR（语种={req.language or 'auto'} · 时间戳={'开' if need_timestamps else '关'}）",
                )
                raw = self._rpc(
                    {
                        "cmd": "transcribe",
                        "task_id": task_id,
                        "audio_path": audio_path,
                        "language": req.language,
                        "context": req.context or "",
                        "with_timestamps": need_timestamps,
                        "max_new_tokens": req.max_new_tokens,
                        "max_inference_batch_size": req.max_inference_batch_size,
                    }
                )
                dev = str(raw.get("device") or "")
                self._asr_dev = "cuda" if dev.startswith("cuda") else "cpu"
                task_manager.check_cancelled(task_id)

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
                audio_path = resolve_media_source(audio_ref, ".wav", task_id)
                temp_files.append(audio_path)
            audio_path = self._ensure_audio_wav(audio_path, temp_files, task_id)

            with vram_manager.acquire("qwen3_aligner", auto_load=False, task_id=task_id):
                task_manager.check_cancelled(task_id)
                vram_manager.set_stage("强制对齐推理中", progress_pct=None)
                task_manager.add_event(
                    task_id,
                    "隔离对齐",
                    f"通过隔离守护进程执行 ForcedAligner（语种={req.language} · 粒度={req.granularity} · 文本 {len(req.text)} 字）",
                )
                raw = self._rpc(
                    {
                        "cmd": "align",
                        "task_id": task_id,
                        "audio_path": audio_path,
                        "text": req.text,
                        "language": req.language,
                        "granularity": req.granularity,
                    }
                )
                dev = str(raw.get("device") or "")
                self._aligner_dev = "cuda" if dev.startswith("cuda") else "cpu"
                task_manager.check_cancelled(task_id)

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

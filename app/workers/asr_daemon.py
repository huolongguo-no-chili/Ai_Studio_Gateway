"""
运行在隔离环境（/content/asr_venv/bin/python，Python 3.12）的常驻推理守护进程。
负责热驻留并调度 Qwen3-ASR-1.7B 与 Qwen3-ForcedAligner-0.6B，避免每次请求重复冷加载。
协议：stdin 逐行接收 JSON 请求，原始 stdout 逐行返回 JSON 响应，其余所有日志重定向至 stderr。
"""

from __future__ import annotations

import ctypes
import dataclasses
import gc
import json
import platform
import sys
import traceback
from typing import Any, Dict, List, Optional


# 将普通 print 与第三方库输出全部重定向到 stderr，确保协议管道零污染
PROTO_OUT = sys.stdout
sys.stdout = sys.stderr

import torch  # noqa: E402


def _send(payload: Dict[str, Any]) -> None:
    PROTO_OUT.write(json.dumps(payload, ensure_ascii=False) + "\n")
    PROTO_OUT.flush()


def _free_cuda() -> None:
    gc.collect()
    if torch.cuda.is_available():
        try:
            torch.cuda.synchronize()
        except Exception:
            pass
        torch.cuda.empty_cache()
        if hasattr(torch.cuda, "ipc_collect"):
            torch.cuda.ipc_collect()
    if platform.system() == "Linux":
        try:
            ctypes.CDLL("libc.so.6").malloc_trim(0)
        except Exception:
            pass


def _move_wrapper_device(wrapper: Any, target_dev: str) -> bool:
    """尝试原地迁移 Qwen3ASRModel / Qwen3ForcedAligner 内部 torch 模型设备。"""
    moved = False
    for attr in ("model", "forced_aligner"):
        sub = getattr(wrapper, attr, None)
        if sub is None:
            continue
        inner = getattr(sub, "model", sub)
        if hasattr(inner, "to"):
            try:
                inner.to(target_dev)
                moved = True
            except Exception:
                return False
    if hasattr(wrapper, "device"):
        try:
            wrapper.device = torch.device(target_dev)
        except Exception:
            pass
    return moved


def _normalize_timestamps(raw: Any) -> List[Dict[str, Any]]:
    """把 qwen_asr 返回的 ForcedAlignResult / dataclass / list 统一转换为标准字典列表。"""
    if raw is None:
        return []

    # ForcedAlignResult 支持迭代或包含 items 属性
    items_iter: Any = raw
    if hasattr(raw, "items") and not isinstance(raw, dict):
        items_iter = raw.items
    if isinstance(items_iter, (list, tuple)) and len(items_iter) == 1:
        first = items_iter[0]
        if isinstance(first, (list, tuple)) or (
            hasattr(first, "__iter__") and not isinstance(first, (str, bytes, dict))
        ):
            items_iter = first

    out: List[Dict[str, Any]] = []
    try:
        for item in items_iter:
            if isinstance(item, dict):
                text = str(item.get("text", ""))
                st = float(item.get("start_time", item.get("start", 0.0)))
                et = float(item.get("end_time", item.get("end", st)))
            elif dataclasses.is_dataclass(item):
                d = dataclasses.asdict(item)
                text = str(d.get("text", ""))
                st = float(d.get("start_time", d.get("start", 0.0)))
                et = float(d.get("end_time", d.get("end", st)))
            else:
                text = str(getattr(item, "text", ""))
                st = float(getattr(item, "start_time", getattr(item, "start", 0.0)))
                et = float(getattr(item, "end_time", getattr(item, "end", st)))
            out.append(
                {
                    "text": text,
                    "start_time": round(st, 3),
                    "end_time": round(et, 3),
                }
            )
    except TypeError:
        return []
    return out


def _apply_granularity(items: List[Dict[str, Any]], granularity: str) -> List[Dict[str, Any]]:
    """当请求字级（char）粒度且原生单元为多字符词时，按字符比例细分时间轴。"""
    if granularity != "char":
        return items
    expanded: List[Dict[str, Any]] = []
    for item in items:
        text = str(item.get("text", ""))
        st = float(item.get("start_time", 0.0))
        et = float(item.get("end_time", st))
        if len(text) <= 1:
            expanded.append(item)
            continue
        dur = max(0.0, et - st)
        step = dur / len(text) if len(text) > 0 else 0.0
        for idx, ch in enumerate(text):
            c_st = st + idx * step
            c_et = et if idx == len(text) - 1 else st + (idx + 1) * step
            expanded.append(
                {
                    "text": ch,
                    "start_time": round(c_st, 3),
                    "end_time": round(c_et, 3),
                }
            )
    return expanded


class DaemonState:
    def __init__(self) -> None:
        self.asr_model: Any = None
        self.asr_config: Optional[Dict[str, Any]] = None
        self.asr_device: Optional[str] = None
        self.aligner_model: Any = None
        self.aligner_dir: Optional[str] = None
        self.aligner_device: Optional[str] = None

    def unload_asr(self) -> None:
        if self.asr_model is not None:
            self.asr_model = None
            self.asr_config = None
            self.asr_device = None
            _free_cuda()

    def unload_aligner(self) -> None:
        if self.aligner_model is not None:
            self.aligner_model = None
            self.aligner_dir = None
            self.aligner_device = None
            _free_cuda()

    def unload_all(self) -> None:
        self.asr_model = None
        self.asr_config = None
        self.asr_device = None
        self.aligner_model = None
        self.aligner_dir = None
        self.aligner_device = None
        _free_cuda()

    def ensure_asr(
        self,
        asr_dir: str,
        aligner_dir: str,
        with_timestamps: bool,
        max_new_tokens: int,
        max_inference_batch_size: int,
        target_device: Optional[str] = None,
    ) -> Any:
        desired_dev = target_device or ("cuda:0" if torch.cuda.is_available() else "cpu")
        # 仅加载进 GPU 显存时才清掉在 GPU 上的独立 Aligner（保留已在 CPU RAM 中的 Aligner）
        if desired_dev.startswith("cuda") and self.aligner_device != "cpu":
            self.unload_aligner()

        desired = {
            "asr_dir": asr_dir,
            "aligner_dir": aligner_dir if with_timestamps else None,
            "with_timestamps": bool(with_timestamps),
            "max_new_tokens": int(max_new_tokens),
            "max_inference_batch_size": int(max_inference_batch_size),
        }

        if self.asr_model is not None and self.asr_config is not None:
            same_dir = self.asr_config["asr_dir"] == desired["asr_dir"]
            aligner_ok = (not desired["with_timestamps"]) or bool(
                self.asr_config["with_timestamps"]
            )
            tokens_ok = (
                self.asr_config["max_new_tokens"] == desired["max_new_tokens"]
                and self.asr_config["max_inference_batch_size"]
                == desired["max_inference_batch_size"]
            )
            if same_dir and aligner_ok and tokens_ok:
                if self.asr_device == desired_dev:
                    return self.asr_model
                if _move_wrapper_device(self.asr_model, desired_dev):
                    self.asr_device = desired_dev
                    if desired_dev == "cpu":
                        _free_cuda()
                    return self.asr_model

        self.unload_asr()
        from qwen_asr import Qwen3ASRModel

        dtype = torch.bfloat16 if torch.cuda.is_available() else torch.float32
        kwargs: Dict[str, Any] = {
            "dtype": dtype,
            "device_map": desired_dev,
            "max_new_tokens": int(max_new_tokens),
            "max_inference_batch_size": int(max_inference_batch_size),
        }
        if with_timestamps:
            kwargs["forced_aligner"] = aligner_dir
            kwargs["forced_aligner_kwargs"] = {
                "dtype": dtype,
                "device_map": desired_dev,
            }
        self.asr_model = Qwen3ASRModel.from_pretrained(asr_dir, **kwargs)
        self.asr_config = desired
        self.asr_device = desired_dev
        return self.asr_model

    def ensure_aligner(
        self, aligner_dir: str, target_device: Optional[str] = None
    ) -> Any:
        desired_dev = target_device or ("cuda:0" if torch.cuda.is_available() else "cpu")
        if desired_dev.startswith("cuda") and self.asr_device != "cpu":
            self.unload_asr()
        if self.aligner_model is not None and self.aligner_dir == aligner_dir:
            if self.aligner_device == desired_dev:
                return self.aligner_model
            if _move_wrapper_device(self.aligner_model, desired_dev):
                self.aligner_device = desired_dev
                if desired_dev == "cpu":
                    _free_cuda()
                return self.aligner_model

        self.unload_aligner()
        from qwen_asr import Qwen3ForcedAligner

        dtype = torch.bfloat16 if torch.cuda.is_available() else torch.float32
        self.aligner_model = Qwen3ForcedAligner.from_pretrained(
            aligner_dir,
            dtype=dtype,
            device_map=desired_dev,
        )
        self.aligner_dir = aligner_dir
        self.aligner_device = desired_dev
        return self.aligner_model


def _resolve_asr_language(model: Any, requested: Optional[str]) -> Optional[str]:
    """兼容官方 30 核心语言与 22 中文方言：若底层仅校验核心语种列表则平滑映射。"""
    if not requested or requested.lower() == "auto":
        return None
    supported: Optional[List[str]] = None
    if hasattr(model, "get_supported_languages"):
        try:
            supported = list(model.get_supported_languages())
        except Exception:
            supported = None

    if supported:
        lower_map = {s.lower(): s for s in supported}
        if requested.lower() in lower_map:
            return lower_map[requested.lower()]
        # 若请求的是 22 种中文方言而底层仅接受核心语言列表
        if requested.lower().startswith("cantonese"):
            return lower_map.get("cantonese")
        return None
    return requested


def main() -> None:
    state = DaemonState()
    _send({"ok": True, "event": "ready", "cuda": torch.cuda.is_available()})

    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
            cmd = req.get("cmd")

            if cmd == "ping":
                _send({"ok": True, "data": {"alive": True}})

            elif cmd == "unload":
                target = req.get("target")
                if target == "asr":
                    state.unload_asr()
                elif target == "aligner":
                    state.unload_aligner()
                else:
                    state.unload_all()
                _send({"ok": True, "data": {"unloaded": target or "all"}})

            elif cmd == "preload_asr":
                state.ensure_asr(
                    asr_dir=req["asr_dir"],
                    aligner_dir=req["aligner_dir"],
                    with_timestamps=bool(req.get("with_timestamps", False)),
                    max_new_tokens=int(req.get("max_new_tokens", 1024)),
                    max_inference_batch_size=int(req.get("max_inference_batch_size", 32)),
                    target_device=req.get("target_device"),
                )
                _send({"ok": True, "data": {"loaded": "qwen3_asr", "device": state.asr_device}})

            elif cmd == "preload_asr_ram":
                state.ensure_asr(
                    asr_dir=req["asr_dir"],
                    aligner_dir=req["aligner_dir"],
                    with_timestamps=bool(req.get("with_timestamps", False)),
                    max_new_tokens=int(req.get("max_new_tokens", 1024)),
                    max_inference_batch_size=int(req.get("max_inference_batch_size", 32)),
                    target_device="cpu",
                )
                _send({"ok": True, "data": {"loaded_ram": "qwen3_asr", "device": "cpu"}})

            elif cmd == "preload_aligner":
                state.ensure_aligner(req["aligner_dir"], target_device=req.get("target_device"))
                _send({"ok": True, "data": {"loaded": "qwen3_aligner", "device": state.aligner_device}})

            elif cmd == "preload_aligner_ram":
                state.ensure_aligner(req["aligner_dir"], target_device="cpu")
                _send({"ok": True, "data": {"loaded_ram": "qwen3_aligner", "device": "cpu"}})

            elif cmd == "transcribe":
                with_ts = bool(req.get("with_timestamps", False))
                model = state.ensure_asr(
                    asr_dir=req["asr_dir"],
                    aligner_dir=req["aligner_dir"],
                    with_timestamps=with_ts,
                    max_new_tokens=int(req.get("max_new_tokens", 1024)),
                    max_inference_batch_size=int(req.get("max_inference_batch_size", 32)),
                )
                lang_param = _resolve_asr_language(model, req.get("language"))
                transcribe_kwargs: Dict[str, Any] = {
                    "audio": [req["audio_path"]],
                    "language": lang_param,
                    "return_time_stamps": with_ts,
                }
                ctx = (req.get("context") or "").strip()
                if ctx:
                    transcribe_kwargs["context"] = ctx
                try:
                    results = model.transcribe(**transcribe_kwargs)
                except TypeError:
                    transcribe_kwargs.pop("context", None)
                    results = model.transcribe(**transcribe_kwargs)
                r = results[0]
                ts_items = _normalize_timestamps(getattr(r, "time_stamps", None)) if with_ts else []
                _send(
                    {
                        "ok": True,
                        "data": {
                            "language": getattr(r, "language", None),
                            "effective_language_hint": lang_param,
                            "text": getattr(r, "text", "") or "",
                            "timestamps": ts_items,
                            "device": state.asr_device,
                        },
                    }
                )

            elif cmd == "align":
                aligner = state.ensure_aligner(req["aligner_dir"])
                results = aligner.align(
                    audio=req["audio_path"],
                    text=req["text"],
                    language=req["language"],
                )
                first_res = results[0] if isinstance(results, (list, tuple)) and results else results
                raw_items = _normalize_timestamps(first_res)
                granularity = req.get("granularity", "word")
                items = _apply_granularity(raw_items, granularity)
                _send(
                    {
                        "ok": True,
                        "data": {
                            "language": req["language"],
                            "granularity": granularity,
                            "alignments": items,
                            "device": state.aligner_device,
                        },
                    }
                )

            elif cmd == "shutdown":
                state.unload_all()
                _send({"ok": True, "data": {"shutdown": True}})
                break

            else:
                _send({"ok": False, "error": f"未知命令: {cmd}"})

        except Exception as exc:
            _send(
                {
                    "ok": False,
                    "error": str(exc),
                    "traceback": traceback.format_exc()[-1500:],
                }
            )


if __name__ == "__main__":
    main()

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
import threading
import math
import unicodedata
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from app.core.residency import inspect_components, materialize_cpu_weights
from typing import Any, Dict, List, Optional


# 将普通 print 与第三方库输出全部重定向到 stderr，确保协议管道零污染
PROTO_OUT = sys.stdout
if __name__ == "__main__":
    sys.stdout = sys.stderr

import torch  # noqa: E402


_output_lock = threading.Lock()


def _send(payload):
    with _output_lock:
        PROTO_OUT.write(json.dumps(payload, ensure_ascii=True) + chr(10))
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


def _source_spans(text, tokens):
    """Map upstream lexical units back to exact slices of the provided transcript."""

    def lexical(char):
        return "".join(c for c in unicodedata.normalize("NFKD", char).casefold() if c.isalnum())

    indexed = [(unit, i) for i, char in enumerate(text) for unit in lexical(char)]
    comparable = "".join(unit for unit, _ in indexed)
    starts, cursor = [], 0
    for token in tokens:
        key = "".join(lexical(c) for c in token)
        if not key or not comparable.startswith(key, cursor):
            raise ValueError("对齐词与输入原文不一致，无法生成可信时间轴")
        starts.append(indexed[cursor][1] if starts else 0)
        cursor += len(key)
    if cursor != len(indexed) or not starts:
        raise ValueError("对齐结果未覆盖所给原文")
    return [text[a:b] for a, b in zip(starts, starts[1:] + [len(text)])]


def _source_words(text, items):
    spans = _source_spans(text, [row["text"] for row in items])
    previous_end = 0.0
    for row, span in zip(items, spans):
        st, et = row["start_time"], row["end_time"]
        if not math.isfinite(st) or not math.isfinite(et) or st < previous_end or et < st:
            raise ValueError("引擎返回的时间轴倒序或越界")
        previous_end = et
        row["text"] = span.strip()
    return items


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
        self.asr_device: Optional[str] = None
        self.aligner_model: Any = None
        self.aligner_device: Optional[str] = None

    def unload_asr(self) -> None:
        if self.asr_model is not None:
            self.asr_model = None
            self.asr_device = None
            _free_cuda()

    def unload_aligner(self) -> None:
        if self.aligner_model is not None:
            self.aligner_model = None
            self.aligner_device = None
            _free_cuda()

    def unload_all(self) -> None:
        self.asr_model = None
        self.asr_device = None
        self.aligner_model = None
        self.aligner_device = None
        _free_cuda()

    def probe(self, target):
        wrapper = getattr(self, target + "_model")
        return inspect_components({target: wrapper.model} if wrapper is not None else {})

    def preload(self, target, folder, device, allow_cold):
        wrapper = getattr(self, target + "_model")
        if wrapper is None:
            if device != "cpu" or not allow_cold:
                raise ValueError("请先从 SSD 手动入驻内存")
            from qwen_asr import Qwen3ASRModel, Qwen3ForcedAligner

            factory = Qwen3ASRModel if target == "asr" else Qwen3ForcedAligner
            dtype = torch.bfloat16 if torch.cuda.is_available() else torch.float32
            wrapper = factory.from_pretrained(folder, dtype=dtype, device_map="cpu", local_files_only=True)
            materialize_cpu_weights({target: wrapper.model})
            setattr(self, target + "_model", wrapper)
        else:
            wrapper.model.to(device)
            wrapper.device = torch.device(device)
        setattr(self, target + "_device", device)
        return {"device": device}

    def require(self, target):
        if not self.probe(target)["in_vram"]:
            raise ValueError(f"{target} 尚未完整驻留 GPU")
        return getattr(self, target + "_model")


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


def _asr_windows(path):
    from qwen_asr.inference.utils import (
        SAMPLE_RATE,
        normalize_audios,
        split_audio_into_chunks,
        merge_languages,
    )

    waveform = normalize_audios(path)[0]
    chunks = split_audio_into_chunks(wav=waveform, sr=SAMPLE_RATE, max_chunk_sec=25, search_expand_sec=5)
    return (
        [
            (samples, offset, min(len(samples) / SAMPLE_RATE, len(waveform) / SAMPLE_RATE - offset))
            for samples, offset in chunks
            if len(waveform) / SAMPLE_RATE > offset
        ],
        SAMPLE_RATE,
        merge_languages,
    )


def _align_windows(aligner, req, checkpoint, progress):
    from qwen_asr.inference.utils import SAMPLE_RATE, normalize_audios

    wav = normalize_audios(req["audio_path"])[0]
    return _align_transcript(aligner, wav, SAMPLE_RATE, req["text"], req["language"], checkpoint, progress)


def _align_transcript(aligner, wav, rate, text, language, checkpoint, progress):
    """Use native word times and match an acoustic anchor across overlapping 30-second windows."""
    words, _ = aligner.aligner_processor.encode_timestamp(text, language)
    spans = _source_spans(text, words)
    cursor, anchor = 0, None
    rows = []
    duration = len(wav) / rate
    if not duration:
        raise ValueError("音频为空")

    def silent(samples):
        return not len(samples) or max(abs(float(samples.min())), abs(float(samples.max()))) < 0.0001

    for pos in range(0, len(wav), 24 * rate):
        checkpoint()
        samples = wav[pos : pos + 30 * rate]
        start, end = pos / rate, (pos + len(samples)) / rate
        final = pos + len(samples) == len(wav)
        count = end - start
        if anchor is None and silent(samples):
            if not final:
                progress("对齐", start + 24, duration)
            if final:
                break
            continue
        left = len(spans) - cursor
        if not left:
            raise ValueError("后续音频仍有信号，无法确认长音频末尾的原文边界")
        # Text density sizes the input only. All published times come from the aligner.
        take = left if final else min(left, max(12, math.ceil(1.5 * left * count / (duration - start))))
        while True:
            checkpoint()
            fragment = "".join(spans[cursor : cursor + take])
            result = aligner.align(audio=(samples, rate), text=fragment, language=language)
            items = _source_words(fragment, _normalize_timestamps(result[0]))
            if [r["text"] for r in items] != [span.strip() for span in spans[cursor : cursor + take]]:
                raise ValueError("分窗处的原文分词不一致，无法确认对齐边界")
            last_word = items[-1]
            if (
                take == left
                or last_word["end_time"] >= count - 1
                or last_word["end_time"] == last_word["start_time"]
                or silent(samples[int(last_word["end_time"] * rate) :])
            ):
                break
            take = min(left, take * 2)
        if anchor is not None and any(
            abs(start + items[0][key] - anchor[key]) > 0.75 for key in ("start_time", "end_time")
        ):
            raise ValueError("相邻音频窗口的原词时间不一致，请分段提交音频与对应原文")
        anchor = None
        if final:
            keep = len(items)
        else:
            keep = next((i for i, row in enumerate(items) if row["end_time"] > 24), len(items))
            if keep < len(items) and 24 <= items[keep]["start_time"] < items[keep]["end_time"] <= count - 0.2:
                anchor = {k: start + items[keep][k] for k in ("start_time", "end_time")}
            elif (
                keep < len(items) and items[keep]["start_time"] < 24 < items[keep]["end_time"] <= count - 0.2
            ):
                # Keep a boundary-straddling word in the window containing its complete audio.
                keep += 1
                if keep < len(items) and items[keep]["end_time"] <= count - 0.2:
                    anchor = {k: start + items[keep][k] for k in ("start_time", "end_time")}
            if anchor is None and not silent(samples[24 * rate :]):
                raise ValueError("窗口重叠区缺少可确认的原词，请分段提交音频与对应原文")
        for row in items[:keep]:
            if row["end_time"] > count + 0.001:
                raise ValueError("对齐时间超出音频窗口")
            rows.append({**row, **{k: round(start + row[k], 3) for k in ("start_time", "end_time")}})
        cursor += keep
        if not final:
            progress("对齐", start + 24, duration)
        if final:
            break
    checkpoint()
    aligned = _source_words(text, rows)
    progress("对齐", duration, duration)
    return aligned


def execute(state, req, cancel):
    cmd = req["cmd"]
    target = "aligner" if "aligner" in cmd else "asr"
    if cmd.startswith("preload_"):
        return state.preload(
            target,
            req[target + "_dir"],
            "cpu" if cmd.endswith("_ram") else "cuda:0",
            req.get("allow_cold") is True,
        )
    if cmd == "unload":
        getattr(state, "unload_" + req["target"])()
        return {"unloaded": req["target"]}
    if cmd not in ("transcribe", "align"):
        raise ValueError("未知命令")
    rid = req["request_id"]
    last = 0
    calls = 0
    audio_pct = None

    def progress(stage, done, total):
        nonlocal audio_pct
        audio_pct = 100 * done / total if total else None
        _send(
            dict(
                request_id=rid,
                event="progress",
                stage=f"{stage}音频 {done:.1f}/{total:.1f} 秒",
                progress_pct=audio_pct,
            )
        )

    def checkpoint(*args):
        nonlocal last, calls
        if cancel.is_set():
            raise InterruptedError("推理已在引擎检查点中止")
        calls += 1
        if time.monotonic() - last > 0.5:
            _send(
                dict(
                    request_id=rid,
                    event="progress",
                    stage=f"音频模型前向计算 · 检查点 {calls}",
                    progress_pct=audio_pct,
                )
            )
            last = time.monotonic()

    def watch(stack, wrapper):
        thinker = wrapper.model.thinker
        modules = [thinker]
        # Stop even on a long single alignment/prefill, at encoder/decoder layer boundaries.
        modules.extend(
            m
            for m in thinker.modules()
            if m is not thinker
            and (
                m.__class__.__name__.endswith("DecoderLayer") or m.__class__.__name__.endswith("EncoderLayer")
            )
        )
        for module in modules:
            hook = module.register_forward_pre_hook(checkpoint)
            stack.callback(hook.remove)

    with ExitStack() as stack:
        checkpoint()
        _send(dict(request_id=rid, event="progress", stage="读取音频并准备分窗", progress_pct=None))
        if cmd == "align":
            aligner = state.require("aligner")
            watch(stack, aligner)
            items = _apply_granularity(
                _align_windows(aligner, req, checkpoint, progress), req.get("granularity", "word")
            )
            checkpoint()
            return dict(alignments=items, language=req["language"], device=state.aligner_device)
        model = state.require("asr")
        watch(stack, model)
        timestamps = req.get("with_timestamps", False)
        lang = _resolve_asr_language(model, req.get("language"))
        aligner = state.require("aligner") if timestamps else None
        if aligner:
            watch(stack, aligner)
            languages = aligner.get_supported_languages()
            if lang and languages and lang.lower() not in {l.lower() for l in languages}:
                raise ValueError("所选语言不支持强制时间对齐")
        for key, value in (
            ("max_new_tokens", req["max_new_tokens"]),
            ("max_inference_batch_size", req["max_inference_batch_size"]),
            ("forced_aligner", aligner),
        ):
            stack.callback(setattr, model, key, getattr(model, key))
            setattr(model, key, value)
        windows, sample_rate, merge_languages = _asr_windows(req["audio_path"])
        total = sum(length for _, _, length in windows)
        completed = 0.0
        texts, languages, alignment = [], [], []
        for samples, offset, length in windows:
            checkpoint()
            (row,) = model.transcribe(
                audio=[(samples, sample_rate)],
                language=lang,
                context=req.get("context", ""),
                return_time_stamps=timestamps,
            )
            texts.append(row.text)
            languages.append(row.language)
            if timestamps:
                for item in _normalize_timestamps(row.time_stamps):
                    alignment.append(
                        {
                            **item,
                            "start_time": round(offset + item["start_time"], 3),
                            "end_time": round(offset + item["end_time"], 3),
                        }
                    )
            completed += length
            checkpoint()
            progress("识别", completed, total)
        return dict(
            language=merge_languages(languages),
            effective_language_hint=lang,
            text="".join(texts),
            device=state.asr_device,
            timestamps=alignment,
        )


def main():
    state = DaemonState()
    active = {}
    lock = threading.Lock()

    def run(req, event):
        rid = req["request_id"]
        try:
            data = execute(state, req, event)
            _send(dict(ok=True, request_id=rid, data=data))
        except Exception as exc:
            _send(dict(ok=False, request_id=rid, error=str(exc), cancelled=event.is_set()))
        finally:
            with lock:
                active.pop(rid, None)

    _send(dict(ok=True, event="ready", protocol=2))
    with ThreadPoolExecutor(max_workers=1) as compute:
        for line in sys.stdin:
            req = json.loads(line)
            rid = req.get("request_id")
            if req["cmd"] == "cancel":
                with lock:
                    if rid in active:
                        active[rid].set()
            elif req["cmd"] == "ping":
                _send(dict(event="pong", request_id=rid))
            elif req["cmd"] == "probe":
                try:
                    _send(dict(ok=True, request_id=rid, data=state.probe(req["target"])))
                except Exception as exc:
                    _send(dict(ok=False, request_id=rid, error=str(exc)))
            elif req["cmd"] == "shutdown":
                break
            else:
                event = threading.Event()
                with lock:
                    active[rid] = event
                compute.submit(run, req, event)
        with lock:
            for event in active.values():
                event.set()


if __name__ == "__main__":
    main()

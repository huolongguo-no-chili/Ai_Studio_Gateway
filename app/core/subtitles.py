"""逐词/逐字时间戳分句与 SRT / WebVTT 格式化工具。"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

SENTENCE_END_RE = re.compile(r"[。！？!?\.；;]$")
CLAUSE_END_RE = re.compile(r"[，,、：:]$")


def _format_srt_time(seconds: float) -> str:
    ms_total = max(0, int(round(seconds * 1000)))
    hours, rem = divmod(ms_total, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def _format_vtt_time(seconds: float) -> str:
    ms_total = max(0, int(round(seconds * 1000)))
    hours, rem = divmod(ms_total, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}.{ms:03d}"


def _join_tokens(tokens: List[str]) -> str:
    """智能拼接中英文 token：中文直接拼接，英文词之间自动补空格。"""
    if not tokens:
        return ""
    out: List[str] = []
    for tok in tokens:
        if not tok:
            continue
        if not out:
            out.append(tok)
            continue
        prev = out[-1]
        prev_ascii = prev[-1].isascii() and (prev[-1].isalnum() or prev[-1] in ",.!?;:")
        curr_ascii = tok[0].isascii() and tok[0].isalnum()
        if prev_ascii and curr_ascii:
            out.append(" " + tok)
        else:
            out.append(tok)
    return "".join(out).strip()


def group_timestamps_to_segments(
    items: List[Dict[str, Any]],
    max_chars: int = 38,
    max_pause_sec: float = 0.8,
    max_duration_sec: float = 6.0,
) -> List[Dict[str, Any]]:
    """将词/字级时间戳按停顿、标点和长度聚合成适合字幕展示的语义片段。"""
    if not items:
        return []

    segments: List[Dict[str, Any]] = []
    buf_tokens: List[str] = []
    seg_start: Optional[float] = None
    seg_end: float = 0.0

    def _flush() -> None:
        nonlocal buf_tokens, seg_start, seg_end
        if buf_tokens and seg_start is not None:
            segments.append(
                {
                    "start_time": round(seg_start, 3),
                    "end_time": round(max(seg_end, seg_start + 0.05), 3),
                    "text": _join_tokens(buf_tokens),
                }
            )
        buf_tokens = []
        seg_start = None
        seg_end = 0.0

    for item in items:
        tok = str(item.get("text", "")).strip()
        start = float(item.get("start_time", 0.0))
        end = float(item.get("end_time", start))
        if not tok:
            continue

        if seg_start is not None:
            pause = start - seg_end
            projected_len = len(_join_tokens(buf_tokens + [tok]))
            projected_dur = end - seg_start
            if pause >= max_pause_sec or projected_len > max_chars or projected_dur > max_duration_sec:
                _flush()

        if seg_start is None:
            seg_start = start
        buf_tokens.append(tok)
        seg_end = max(seg_end, end)

        if SENTENCE_END_RE.search(tok):
            _flush()
        elif CLAUSE_END_RE.search(tok) and len(_join_tokens(buf_tokens)) >= max_chars // 2:
            _flush()

    _flush()
    return segments


def render_srt(segments: List[Dict[str, Any]], fallback_text: str = "") -> str:
    """渲染标准 SRT 字幕文本。"""
    if not segments and fallback_text.strip():
        segments = [{"start_time": 0.0, "end_time": 5.0, "text": fallback_text.strip()}]
    blocks: List[str] = []
    for idx, seg in enumerate(segments, start=1):
        start_s = _format_srt_time(float(seg["start_time"]))
        end_s = _format_srt_time(float(seg["end_time"]))
        blocks.append(f"{idx}\n{start_s} --> {end_s}\n{seg['text']}\n")
    return "\n".join(blocks).strip() + ("\n" if blocks else "")


def render_vtt(segments: List[Dict[str, Any]], fallback_text: str = "") -> str:
    """渲染标准 WebVTT 字幕文本。"""
    if not segments and fallback_text.strip():
        segments = [{"start_time": 0.0, "end_time": 5.0, "text": fallback_text.strip()}]
    lines = ["WEBVTT", ""]
    for seg in segments:
        start_s = _format_vtt_time(float(seg["start_time"]))
        end_s = _format_vtt_time(float(seg["end_time"]))
        lines.append(f"{start_s} --> {end_s}")
        lines.append(str(seg["text"]))
        lines.append("")
    return "\n".join(lines).strip() + "\n"

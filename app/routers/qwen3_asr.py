"""Qwen3-ASR-1.7B 独立语音识别路由。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request, Response, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import PlainTextResponse

from app.auth import build_base_url, verify_api_key
from app.core.media import build_dual_openapi_extra, parse_dual_request
from app.core.vram_manager import vram_manager
from app.core.task_manager import task_manager, idempotency_key
from app.errors import GatewayError
from app.schemas.qwen3_asr import Qwen3ASRRequest
from app.services.qwen3_asr_client import qwen3_asr_client

router = APIRouter(prefix="/api/v1/qwen3-asr", tags=["Qwen3-ASR-1.7B"])


@router.post(
    "/transcriptions",
    dependencies=[Depends(verify_api_key)],
    openapi_extra=build_dual_openapi_extra(
        Qwen3ASRRequest,
        file_fields={"file": ".wav"},
    ),
)
async def create_transcription(request: Request, response: Response) -> Any:
    """
    调用隔离环境下的 Qwen/Qwen3-ASR-1.7B 执行 30 语言 + 22 方言语音识别，
    支持可选串联 ForcedAligner 时间轴及 json / text / srt / vtt 返回格式。
    """
    if not task_manager.known_key(idempotency_key(request)):
        await run_in_threadpool(vram_manager.require_ready, "qwen3_asr")
    req, single_files, _ = await parse_dual_request(
        request,
        Qwen3ASRRequest,
        file_fields={"file": ".wav", "audio_file": ".wav"},
    )
    uploaded = single_files.get("file") or single_files.get("audio_file")
    if not uploaded and not req.resolve_audio_ref():
        raise GatewayError(
            code="missing_audio",
            message="请上传音频文件或提供 audio / audio_url / audio_base64",
            status_code=400,
        )

    summary = {
        "language": req.language,
        "with_timestamps": req.with_timestamps,
        "format": req.response_format,
    }
    request_details = {
        **req.model_dump(exclude_none=True),
        "_resolved": {
            "uploaded_file": uploaded is not None,
        },
    }

    if req.sync:
        result = await run_in_threadpool(
            task_manager.record_sync,
            "qwen3_asr",
            lambda tid: qwen3_asr_client.transcribe(req, uploaded, task_id=tid),
            summary,
            "POST /api/v1/qwen3-asr/transcriptions",
            request_details,
        )
        if req.response_format == "text":
            return PlainTextResponse(result["text"])
        if req.response_format == "srt":
            return PlainTextResponse(result.get("srt") or "")
        if req.response_format == "vtt":
            return PlainTextResponse(result.get("vtt") or "")
        return result

    response.status_code = status.HTTP_202_ACCEPTED
    base_url = build_base_url(request)
    return await run_in_threadpool(
        task_manager.submit,
        model="qwen3_asr",
        fn=lambda tid: qwen3_asr_client.transcribe(req, uploaded, task_id=tid),
        params_summary=summary,
        base_url=base_url,
        endpoint="POST /api/v1/qwen3-asr/transcriptions",
        request_details=request_details,
    )

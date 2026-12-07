"""Qwen3-ForcedAligner-0.6B 独立毫秒级强制时间轴对齐路由。"""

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
from app.schemas.qwen3_aligner import Qwen3AlignerRequest
from app.services.qwen3_asr_client import qwen3_asr_client

router = APIRouter(prefix="/api/v1/qwen3-aligner", tags=["Qwen3-ForcedAligner-0.6B"])


@router.post(
    "/alignments",
    dependencies=[Depends(verify_api_key)],
    openapi_extra=build_dual_openapi_extra(
        Qwen3AlignerRequest,
        file_fields={"file": ".wav"},
    ),
)
async def create_alignment(request: Request, response: Response) -> Any:
    """
    独立调用 Qwen/Qwen3-ForcedAligner-0.6B 对已知文本与音频进行毫秒级强制对齐，
    绝不重跑 ASR 改写原词，严格校验官方支持的 11 种语言。
    """
    if not task_manager.known_key(idempotency_key(request)):
        await run_in_threadpool(vram_manager.require_ready, "qwen3_aligner")
    req, single_files, _ = await parse_dual_request(
        request,
        Qwen3AlignerRequest,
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
        "granularity": req.granularity,
        "text_len": len(req.text),
        "format": req.response_format,
    }
    request_details = {
        **req.model_dump(exclude_none=True),
        "_resolved": {
            "uploaded_file": uploaded is not None,
            "text_chars": len(req.text),
        },
    }

    if req.sync:
        result = await run_in_threadpool(
            task_manager.record_sync,
            "qwen3_aligner",
            lambda tid: qwen3_asr_client.align(req, uploaded, task_id=tid),
            summary,
            "POST /api/v1/qwen3-aligner/alignments",
            request_details,
        )
        if req.response_format == "srt":
            return PlainTextResponse(result["srt"])
        if req.response_format == "vtt":
            return PlainTextResponse(result["vtt"])
        return result

    response.status_code = status.HTTP_202_ACCEPTED
    base_url = build_base_url(request)
    return await run_in_threadpool(
        task_manager.submit,
        model="qwen3_aligner",
        fn=lambda tid: qwen3_asr_client.align(req, uploaded, task_id=tid),
        params_summary=summary,
        base_url=base_url,
        endpoint="POST /api/v1/qwen3-aligner/alignments",
        request_details=request_details,
    )

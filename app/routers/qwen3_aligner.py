"""Qwen3-ForcedAligner-0.6B 独立毫秒级强制时间轴对齐路由。"""

from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import PlainTextResponse

from app.auth import verify_api_key
from app.core.dispatcher import InferencePlan, dispatch_inference
from app.core.media import build_dual_openapi_extra
from app.errors import GatewayError
from app.schemas.qwen3_aligner import Qwen3AlignerRequest
from app.services.qwen3_asr_client import qwen3_asr_client

router = APIRouter(prefix="/api/v1/qwen3-aligner", tags=["Qwen3-ForcedAligner-0.6B"])


@router.post(
    "/alignments",
    dependencies=[Depends(verify_api_key)],
    openapi_extra=build_dual_openapi_extra(Qwen3AlignerRequest, file_fields={"file": ".wav"}),
)
async def create_alignment(request: Request, response: Response) -> Any:
    """独立调用 Qwen/Qwen3-ForcedAligner-0.6B 执行已知文本与音频毫秒级强制对齐（时间轴持久落库）。"""

    def _prepare(req: Qwen3AlignerRequest, single_files: Dict[str, str], _: Any) -> InferencePlan:
        uploaded = single_files.get("file") or single_files.get("audio_file")
        if not uploaded and not req.resolve_audio_ref():
            raise GatewayError(
                code="missing_audio",
                message="请上传音频文件或提供 audio / audio_url / audio_base64",
                status_code=400,
            )

        def _fmt(result: Dict[str, Any]) -> Any:
            if req.response_format == "srt":
                return PlainTextResponse(result["srt"])
            if req.response_format == "vtt":
                return PlainTextResponse(result["vtt"])
            return result

        return InferencePlan(
            is_sync=req.sync,
            summary={
                "language": req.language,
                "granularity": req.granularity,
                "text_len": len(req.text),
                "format": req.response_format,
            },
            request_details={
                **req.model_dump(exclude_none=True),
                "_resolved": {"uploaded_file": uploaded is not None, "text_chars": len(req.text)},
            },
            runner=lambda tid, _base_url: qwen3_asr_client.align(req, uploaded, task_id=tid),
            format_sync_response=_fmt,
        )

    return await dispatch_inference(
        request=request,
        response=response,
        model_id="qwen3_aligner",
        endpoint="POST /api/v1/qwen3-aligner/alignments",
        schema_cls=Qwen3AlignerRequest,
        file_fields={"file": ".wav", "audio_file": ".wav"},
        prepare=_prepare,
    )

"""Qwen3-ASR-1.7B 独立语音识别路由。"""

from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import PlainTextResponse

from app.auth import verify_api_key
from app.core.dispatcher import InferencePlan, dispatch_inference
from app.core.media import build_dual_openapi_extra
from app.errors import GatewayError
from app.schemas.qwen3_asr import Qwen3ASRRequest
from app.services.qwen3_asr_client import qwen3_asr_client

router = APIRouter(prefix="/api/v1/qwen3-asr", tags=["Qwen3-ASR-1.7B"])


@router.post(
    "/transcriptions",
    dependencies=[Depends(verify_api_key)],
    openapi_extra=build_dual_openapi_extra(Qwen3ASRRequest, file_fields={"file": ".wav"}),
)
async def create_transcription(request: Request, response: Response) -> Any:
    """调用隔离环境下的 Qwen/Qwen3-ASR-1.7B 执行 30 语言 + 22 方言语音识别（转写文本持久落库）。"""

    def _prepare(req: Qwen3ASRRequest, single_files: Dict[str, str], _: Any) -> InferencePlan:
        uploaded = single_files.get("file") or single_files.get("audio_file")
        if not uploaded and not req.resolve_audio_ref():
            raise GatewayError(
                code="missing_audio",
                message="请上传音频文件或提供 audio / audio_url / audio_base64",
                status_code=400,
            )

        def _fmt(result: Dict[str, Any]) -> Any:
            if req.response_format == "text":
                return PlainTextResponse(result["text"])
            if req.response_format == "srt":
                return PlainTextResponse(result.get("srt") or "")
            if req.response_format == "vtt":
                return PlainTextResponse(result.get("vtt") or "")
            return result

        return InferencePlan(
            is_sync=req.sync,
            summary={
                "language": req.language,
                "with_timestamps": req.with_timestamps,
                "format": req.response_format,
            },
            request_details={
                **req.model_dump(exclude_none=True),
                "_resolved": {"uploaded_file": uploaded is not None},
            },
            runner=lambda tid, _base_url: qwen3_asr_client.transcribe(req, uploaded, task_id=tid),
            format_sync_response=_fmt,
        )

    return await dispatch_inference(
        request=request,
        response=response,
        model_id="qwen3_asr",
        endpoint="POST /api/v1/qwen3-asr/transcriptions",
        schema_cls=Qwen3ASRRequest,
        file_fields={"file": ".wav", "audio_file": ".wav"},
        prepare=_prepare,
    )

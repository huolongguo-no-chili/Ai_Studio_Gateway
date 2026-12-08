"""BS-RoFormer Viperx-1297 独立人声与伴奏分离路由。"""

from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, Request, Response, status
from fastapi.concurrency import run_in_threadpool

from app.auth import build_base_url, verify_api_key
from app.core.media import build_dual_openapi_extra, parse_dual_request
from app.core.vram_manager import vram_manager
from app.core.task_manager import task_manager, idempotency_key
from app.errors import GatewayError
from app.schemas.bs_roformer import BSRoFormerRequest
from app.services.bs_roformer import bs_roformer_service

router = APIRouter(prefix="/api/v1/bs-roformer", tags=["BS-RoFormer Viperx-1297"])


@router.post(
    "/separations",
    dependencies=[Depends(verify_api_key)],
    openapi_extra=build_dual_openapi_extra(
        BSRoFormerRequest,
        file_fields={"file": ".wav"},
    ),
)
async def create_separation(request: Request, response: Response) -> Dict[str, Any]:
    """
    使用 BS-RoFormer Viperx-1297 执行人声与伴奏分离。
    支持文件上传 / URL / Base64，完整暴露输出格式、采样率、单轨导出、归一化与 MDXC 高级参数。
    """
    if not task_manager.known_key(idempotency_key(request)):
        await run_in_threadpool(vram_manager.require_ready, "bs_roformer")
    req, single_files, _ = await parse_dual_request(
        request,
        BSRoFormerRequest,
        file_fields={"file": ".wav", "audio_file": ".wav"},
    )
    uploaded = single_files.get("file") or single_files.get("audio_file")
    if not uploaded and not req.resolve_audio_ref():
        raise GatewayError(
            code="missing_audio",
            message="请上传音视频文件或提供 audio / audio_url / audio_base64",
            status_code=400,
        )

    base_url = build_base_url(request)
    summary = {
        "format": req.output_format,
        "sample_rate": req.sample_rate,
        "single_stem": req.output_single_stem or "both",
        "overlap": req.mdxc_params.overlap,
    }
    request_details = {
        **req.model_dump(exclude_none=True),
        "_resolved": {
            "uploaded_file": uploaded is not None,
        },
    }

    if req.sync:
        return await run_in_threadpool(
            task_manager.record_sync,
            "bs_roformer",
            lambda tid: bs_roformer_service.separate(
                task_id=tid,
                req=req,
                base_url=base_url,
                uploaded_file=uploaded,
            ),
            summary,
            "POST /api/v1/bs-roformer/separations",
            request_details,
            base_url,
        )

    response.status_code = status.HTTP_202_ACCEPTED
    return await run_in_threadpool(
        task_manager.submit,
        model="bs_roformer",
        fn=lambda tid: bs_roformer_service.separate(
            task_id=tid,
            req=req,
            base_url=base_url,
            uploaded_file=uploaded,
        ),
        params_summary=summary,
        base_url=base_url,
        endpoint="POST /api/v1/bs-roformer/separations",
        request_details=request_details,
    )

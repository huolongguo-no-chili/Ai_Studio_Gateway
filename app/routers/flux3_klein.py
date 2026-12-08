"""FLUX.3 Image Klein 独立图像生成与多图编辑路由。"""

from __future__ import annotations

from typing import Any, Dict, List

from fastapi import APIRouter, Depends, Request, Response, status
from fastapi.concurrency import run_in_threadpool

from app.auth import build_base_url, verify_api_key
from app.core.media import build_dual_openapi_extra, cleanup_temp_files, parse_dual_request
from app.core.vram_manager import vram_manager
from app.core.task_manager import task_manager, idempotency_key
from app.errors import GatewayError
from app.schemas.flux3_klein import Flux3KleinRequest
from app.services.flux3_klein import flux3_klein_service

router = APIRouter(prefix="/api/v1/flux3-klein", tags=["FLUX.3 Image Klein"])


@router.post(
    "/generations",
    dependencies=[Depends(verify_api_key)],
    openapi_extra=build_dual_openapi_extra(
        Flux3KleinRequest,
        multi_file_fields={"reference_files": ".png"},
    ),
)
async def create_flux3_images(request: Request, response: Response) -> Dict[str, Any]:
    """
    执行 black-forest-labs/flux-3-image-klein 文生图或多参考图编辑。
    支持 sync=true 同步返回与 sync=false 异步入队（返回 202）。
    """
    if not task_manager.known_key(idempotency_key(request)):
        await run_in_threadpool(vram_manager.require_ready, "flux3_klein")
    req, single_files, multi_files = await parse_dual_request(
        request,
        Flux3KleinRequest,
        file_fields={"reference_file": ".png"},
        multi_file_fields={"reference_files": ".png"},
    )
    uploaded_refs: List[str] = list(multi_files.get("reference_files", []))
    if "reference_file" in single_files:
        uploaded_refs.append(single_files["reference_file"])

    if len(uploaded_refs) + len(req.reference_images) > 10:
        cleanup_temp_files(uploaded_refs)
        raise GatewayError(
            code="too_many_references",
            message="参考图总数不能超过 10 张（<ref_image_0>..<ref_image_9>）",
            status_code=400,
        )

    base_url = build_base_url(request)
    summary = {
        "prompt": req.prompt[:120],
        "size": f"{req.resolved_width()}x{req.resolved_height()}",
        "steps": req.num_inference_steps,
        "num_images": req.num_images,
        "refs": len(uploaded_refs) + len(req.reference_images),
        "format": req.output_format,
    }
    request_details = {
        **req.model_dump(exclude_none=True),
        "_resolved": {
            "width": req.resolved_width(),
            "height": req.resolved_height(),
            "uploaded_ref_count": len(uploaded_refs),
            "total_ref_count": len(uploaded_refs) + len(req.reference_images),
        },
    }

    if req.sync:
        return await run_in_threadpool(
            task_manager.record_sync,
            "flux3_klein",
            lambda tid: flux3_klein_service.generate(
                task_id=tid,
                req=req,
                base_url=base_url,
                uploaded_ref_files=uploaded_refs,
            ),
            summary,
            "POST /api/v1/flux3-klein/generations",
            request_details,
            base_url,
        )

    response.status_code = status.HTTP_202_ACCEPTED
    return await run_in_threadpool(
        task_manager.submit,
        model="flux3_klein",
        fn=lambda tid: flux3_klein_service.generate(
            task_id=tid,
            req=req,
            base_url=base_url,
            uploaded_ref_files=uploaded_refs,
        ),
        params_summary=summary,
        base_url=base_url,
        endpoint="POST /api/v1/flux3-klein/generations",
        request_details=request_details,
    )

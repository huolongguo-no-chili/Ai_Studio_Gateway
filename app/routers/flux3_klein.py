"""FLUX.3 Image Klein 独立图像生成与多图编辑路由。"""

from __future__ import annotations

from typing import Any, Dict, List

from fastapi import APIRouter, Depends, Request, Response

from app.auth import verify_api_key
from app.core.dispatcher import InferencePlan, dispatch_inference
from app.core.media import build_dual_openapi_extra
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
    """执行 black-forest-labs/flux-3-image-klein 文生图或多参考图编辑（同步或异步全量落库）。"""

    def _prepare(
        req: Flux3KleinRequest,
        single_files: Dict[str, str],
        multi_files: Dict[str, List[str]],
    ) -> InferencePlan:
        uploaded_refs: List[str] = list(multi_files.get("reference_files", []))
        if "reference_file" in single_files:
            uploaded_refs.append(single_files["reference_file"])
        total_refs = len(uploaded_refs) + len(req.reference_images)
        if total_refs > 10:
            raise GatewayError(
                code="too_many_references",
                message="参考图总数不能超过 10 张（<ref_image_0>..<ref_image_9>）",
                status_code=400,
            )
        return InferencePlan(
            is_sync=req.sync,
            summary={
                "prompt": req.prompt[:120],
                "size": f"{req.resolved_width()}x{req.resolved_height()}",
                "steps": req.num_inference_steps,
                "num_images": req.num_images,
                "refs": total_refs,
                "format": req.output_format,
            },
            request_details={
                **req.model_dump(exclude_none=True),
                "_resolved": {
                    "width": req.resolved_width(),
                    "height": req.resolved_height(),
                    "uploaded_ref_count": len(uploaded_refs),
                    "total_ref_count": total_refs,
                },
            },
            runner=lambda tid, base_url: flux3_klein_service.generate(
                task_id=tid,
                req=req,
                base_url=base_url,
                uploaded_ref_files=uploaded_refs,
            ),
        )

    return await dispatch_inference(
        request=request,
        response=response,
        model_id="flux3_klein",
        endpoint="POST /api/v1/flux3-klein/generations",
        schema_cls=Flux3KleinRequest,
        file_fields={"reference_file": ".png"},
        multi_file_fields={"reference_files": ".png"},
        prepare=_prepare,
    )

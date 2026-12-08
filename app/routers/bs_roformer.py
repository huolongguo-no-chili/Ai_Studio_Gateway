"""BS-RoFormer Viperx-1297 独立人声与伴奏分离路由。"""

from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, Request, Response

from app.auth import verify_api_key
from app.core.dispatcher import InferencePlan, dispatch_inference
from app.core.media import build_dual_openapi_extra
from app.errors import GatewayError
from app.schemas.bs_roformer import BSRoFormerRequest
from app.services.bs_roformer import bs_roformer_service

router = APIRouter(prefix="/api/v1/bs-roformer", tags=["BS-RoFormer Viperx-1297"])


@router.post(
    "/separations",
    dependencies=[Depends(verify_api_key)],
    openapi_extra=build_dual_openapi_extra(BSRoFormerRequest, file_fields={"file": ".wav"}),
)
async def create_separation(request: Request, response: Response) -> Dict[str, Any]:
    """使用 BS-RoFormer Viperx-1297 执行人声与伴奏分离（元数据持久落库，音轨当前会话即时下载）。"""

    def _prepare(req: BSRoFormerRequest, single_files: Dict[str, str], _: Any) -> InferencePlan:
        uploaded = single_files.get("file") or single_files.get("audio_file")
        if not uploaded and not req.resolve_audio_ref():
            raise GatewayError(
                code="missing_audio",
                message="请上传音视频文件或提供 audio / audio_url / audio_base64",
                status_code=400,
            )
        return InferencePlan(
            is_sync=req.sync,
            summary={
                "format": req.output_format,
                "sample_rate": req.sample_rate,
                "single_stem": req.output_single_stem or "both",
                "overlap": req.mdxc_params.overlap,
            },
            request_details={
                **req.model_dump(exclude_none=True),
                "_resolved": {"uploaded_file": uploaded is not None},
            },
            runner=lambda tid, base_url: bs_roformer_service.separate(
                task_id=tid,
                req=req,
                base_url=base_url,
                uploaded_file=uploaded,
            ),
        )

    return await dispatch_inference(
        request=request,
        response=response,
        model_id="bs_roformer",
        endpoint="POST /api/v1/bs-roformer/separations",
        schema_cls=BSRoFormerRequest,
        file_fields={"file": ".wav", "audio_file": ".wav"},
        prepare=_prepare,
    )

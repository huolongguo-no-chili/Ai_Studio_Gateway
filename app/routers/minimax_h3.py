"""MiniMax-H3 独立视频生成路由。"""

from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, Request, Response, status

from app.auth import verify_api_key
from app.core.dispatcher import InferencePlan, dispatch_inference
from app.core.media import build_dual_openapi_extra
from app.schemas.minimax_h3 import MiniMaxH3Request
from app.services.minimax_h3 import minimax_h3_service

router = APIRouter(prefix="/api/v1/minimax-h3", tags=["MiniMax-H3"])


@router.post(
    "/generations",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(verify_api_key)],
    openapi_extra=build_dual_openapi_extra(
        MiniMaxH3Request,
        file_fields={"first_frame_file": ".png", "last_frame_file": ".png"},
    ),
)
async def create_minimax_video(request: Request, response: Response) -> Dict[str, Any]:
    """提交 Comfy-Org/MiniMax-H3 异步视频生成任务（支持 JSON 与 Multipart 双协议）。"""

    def _prepare(req: MiniMaxH3Request, single_files: Dict[str, str], _: Any) -> InferencePlan:
        first_file = single_files.get("first_frame_file") or single_files.get("first_frame")
        last_file = single_files.get("last_frame_file") or single_files.get("last_frame")
        return InferencePlan(
            is_sync=False,
            summary={
                "prompt": req.prompt[:120],
                "size": f"{req.resolved_width()}x{req.resolved_height()}",
                "frames": req.resolved_frame_length(),
                "fps": req.fps,
                "steps": req.resolved_steps(),
                "turbo": req.use_turbo_lora,
                "audio": req.enable_audio,
                "format": req.output_format,
            },
            request_details={
                **req.model_dump(exclude_none=True),
                "_resolved": {
                    "width": req.resolved_width(),
                    "height": req.resolved_height(),
                    "frame_length": req.resolved_frame_length(),
                    "steps": req.resolved_steps(),
                    "first_frame_uploaded": bool(first_file),
                    "last_frame_uploaded": bool(last_file),
                },
            },
            runner=lambda tid, base_url: minimax_h3_service.generate(
                task_id=tid,
                req=req,
                base_url=base_url,
                first_frame_file=first_file,
                last_frame_file=last_file,
            ),
        )

    return await dispatch_inference(
        request=request,
        response=response,
        model_id="minimax_h3",
        endpoint="POST /api/v1/minimax-h3/generations",
        schema_cls=MiniMaxH3Request,
        file_fields={"first_frame_file": ".png", "last_frame_file": ".png"},
        prepare=_prepare,
    )

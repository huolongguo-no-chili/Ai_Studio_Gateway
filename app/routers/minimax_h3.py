"""MiniMax-H3 独立视频生成路由。"""

from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, Request, status

from fastapi.concurrency import run_in_threadpool

from app.auth import build_base_url, verify_api_key
from app.core.media import build_dual_openapi_extra, parse_dual_request
from app.core.vram_manager import vram_manager
from app.core.task_manager import task_manager, idempotency_key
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
async def create_minimax_video(request: Request) -> Dict[str, Any]:
    """
    提交 Comfy-Org/MiniMax-H3 异步视频生成任务。
    支持 application/json（首尾帧 URL/Base64）与 multipart/form-data（首尾帧文件上传）。
    """
    if not task_manager.known_key(idempotency_key(request)):
        await run_in_threadpool(vram_manager.require_ready, "minimax_h3")
    req, single_files, _ = await parse_dual_request(
        request,
        MiniMaxH3Request,
        file_fields={"first_frame_file": ".png", "last_frame_file": ".png"},
    )
    first_file = single_files.get("first_frame_file") or single_files.get("first_frame")
    last_file = single_files.get("last_frame_file") or single_files.get("last_frame")
    base_url = build_base_url(request)

    summary = {
        "prompt": req.prompt[:120],
        "size": f"{req.resolved_width()}x{req.resolved_height()}",
        "frames": req.resolved_frame_length(),
        "fps": req.fps,
        "steps": req.resolved_steps(),
        "turbo": req.use_turbo_lora,
        "audio": req.enable_audio,
        "format": req.output_format,
    }
    request_details = {
        **req.model_dump(exclude_none=True),
        "_resolved": {
            "width": req.resolved_width(),
            "height": req.resolved_height(),
            "frame_length": req.resolved_frame_length(),
            "steps": req.resolved_steps(),
            "first_frame_uploaded": bool(first_file),
            "last_frame_uploaded": bool(last_file),
        },
    }

    return await run_in_threadpool(
        task_manager.submit,
        model="minimax_h3",
        fn=lambda tid: minimax_h3_service.generate(
            task_id=tid,
            req=req,
            base_url=base_url,
            first_frame_file=first_file,
            last_frame_file=last_file,
        ),
        params_summary=summary,
        base_url=base_url,
        endpoint="POST /api/v1/minimax-h3/generations",
        request_details=request_details,
    )

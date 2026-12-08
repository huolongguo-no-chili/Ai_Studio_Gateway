"""Tencent Hy-MT3-7B 独立多语种翻译路由。"""

from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, Request, Response

from app.auth import verify_api_key
from app.core.dispatcher import dispatch_parsed_inference, ensure_model_ready_unless_idempotent
from app.schemas.hy_mt3 import HyMT3Request
from app.services.hy_mt3 import hy_mt3_service

router = APIRouter(prefix="/api/v1/hy-mt3", tags=["Tencent Hy-MT3-7B"])


@router.post("/translations", dependencies=[Depends(verify_api_key)])
async def translate_text(req: HyMT3Request, request: Request, response: Response) -> Dict[str, Any]:
    """使用 tencent/Hy-MT3-7B 执行单条或批量多语种高质量翻译（结构化文本译文持久落库）。"""
    await ensure_model_ready_unless_idempotent(request, "hy_mt3")
    count = len(req.texts) if req.texts else 1
    summary = {
        "source_lang": req.source_lang or "auto",
        "target_lang": req.target_lang,
        "format": req.format_type,
        "count": count,
        "glossary_terms": len(req.glossary or {}),
    }
    request_details = {
        **req.model_dump(exclude_none=True),
        "_resolved": {
            "batch_mode": bool(req.texts),
            "item_count": count,
        },
    }

    return await dispatch_parsed_inference(
        request=request,
        response=response,
        model_id="hy_mt3",
        endpoint="POST /api/v1/hy-mt3/translations",
        is_sync=req.sync,
        summary=summary,
        request_details=request_details,
        runner=lambda tid, _base_url: hy_mt3_service.translate(req, task_id=tid),
    )

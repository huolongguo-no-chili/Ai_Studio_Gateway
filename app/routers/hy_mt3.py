"""Tencent Hy-MT3-7B 独立多语种翻译路由。"""

from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, Request, Response, status
from fastapi.concurrency import run_in_threadpool

from app.auth import build_base_url, verify_api_key
from app.core.task_manager import task_manager
from app.schemas.hy_mt3 import HyMT3Request
from app.services.hy_mt3 import hy_mt3_service

router = APIRouter(prefix="/api/v1/hy-mt3", tags=["Tencent Hy-MT3-7B"])


@router.post("/translations", dependencies=[Depends(verify_api_key)])
async def translate_text(req: HyMT3Request, request: Request, response: Response) -> Dict[str, Any]:
    """
    使用 tencent/Hy-MT3-7B 执行单条或批量多语种高质量翻译。
    支持术语表锁定（glossary）、背景上下文（context）及完整采样超参。
    """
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

    base_url = build_base_url(request)
    if req.sync:
        return await run_in_threadpool(
            task_manager.record_sync,
            "hy_mt3",
            lambda tid: hy_mt3_service.translate(req, task_id=tid),
            summary,
            "POST /api/v1/hy-mt3/translations",
            request_details,
            base_url,
        )

    response.status_code = status.HTTP_202_ACCEPTED
    return await run_in_threadpool(
        task_manager.submit,
        model="hy_mt3",
        fn=lambda tid: hy_mt3_service.translate(req, task_id=tid),
        params_summary=summary,
        base_url=base_url,
        endpoint="POST /api/v1/hy-mt3/translations",
        request_details=request_details,
    )

"""Tencent Hy-MT3-7B 独立多语种翻译路由。"""

from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, Request, Response

from app.auth import verify_api_key
from app.core.dispatcher import InferencePlan, dispatch_inference
from app.schemas.hy_mt3 import HyMT3Request
from app.services.hy_mt3 import hy_mt3_service

router = APIRouter(prefix="/api/v1/hy-mt3", tags=["Tencent Hy-MT3-7B"])


@router.post("/translations", dependencies=[Depends(verify_api_key)])
async def translate_text(req: HyMT3Request, request: Request, response: Response) -> Dict[str, Any]:
    """使用 tencent/Hy-MT3-7B 执行单条或批量多语种高质量翻译（结构化文本译文持久落库）。"""

    def _prepare(parsed: HyMT3Request, _s: Any, _m: Any) -> InferencePlan:
        count = len(parsed.texts) if parsed.texts else 1
        return InferencePlan(
            is_sync=parsed.sync,
            summary={
                "source_lang": parsed.source_lang or "auto",
                "target_lang": parsed.target_lang,
                "format": parsed.format_type,
                "count": count,
                "glossary_terms": len(parsed.glossary or {}),
            },
            request_details={
                **parsed.model_dump(exclude_none=True),
                "_resolved": {"batch_mode": bool(parsed.texts), "item_count": count},
            },
            runner=lambda tid, _base_url: hy_mt3_service.translate(parsed, task_id=tid),
        )

    return await dispatch_inference(
        request=request,
        response=response,
        model_id="hy_mt3",
        endpoint="POST /api/v1/hy-mt3/translations",
        parsed_req=req,
        prepare=_prepare,
    )

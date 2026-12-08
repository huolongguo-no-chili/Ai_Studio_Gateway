"""六模型统一推理调度管线（收敛显存就绪拦截、幂等性复核、双入口解析、参数脱敏与同步/异步落库分发）。"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Type

from fastapi import Request, Response, status
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from app.auth import build_base_url
from app.core.media import parse_dual_request
from app.core.task_manager import idempotency_key, task_manager
from app.core.vram_manager import vram_manager


async def ensure_model_ready_unless_idempotent(request: Request, model_id: str) -> None:
    """在解析大型上传载荷前先校验幂等键或模型显存驻留态，未就绪立即返回 409。"""
    if not task_manager.known_key(idempotency_key(request)):
        await run_in_threadpool(vram_manager.require_ready, model_id)


async def dispatch_parsed_inference(
    *,
    request: Request,
    response: Optional[Response],
    model_id: str,
    endpoint: str,
    is_sync: bool,
    summary: Dict[str, Any],
    request_details: Dict[str, Any],
    runner: Callable[[str, str], Dict[str, Any]],
    format_sync_response: Optional[Callable[[Dict[str, Any]], Any]] = None,
) -> Any:
    """
    统一将已解析并完成业务校验的推理请求分发至 TaskManager（全量落库）：
    - runner 签名为 `(task_id, base_url) -> result_dict`
    - is_sync=True 走 `task_manager.record_sync`，可选通过 `format_sync_response` 渲染纯文本/字幕响应；
    - is_sync=False 走 `task_manager.submit` 并统一标记 HTTP 202 Accepted。
    """
    base_url = build_base_url(request)
    if is_sync:
        result = await run_in_threadpool(
            task_manager.record_sync,
            model_id,
            lambda tid: runner(tid, base_url),
            summary,
            endpoint,
            request_details,
            base_url,
        )
        if format_sync_response is not None:
            return format_sync_response(result)
        return result

    if response is not None:
        response.status_code = status.HTTP_202_ACCEPTED
    return await run_in_threadpool(
        task_manager.submit,
        model=model_id,
        fn=lambda tid: runner(tid, base_url),
        params_summary=summary,
        base_url=base_url,
        endpoint=endpoint,
        request_details=request_details,
    )


async def parse_ready_dual_request(
    request: Request,
    model_id: str,
    schema_cls: Type[BaseModel],
    *,
    file_fields: Optional[Dict[str, str]] = None,
    multi_file_fields: Optional[Dict[str, str]] = None,
) -> tuple[Any, Dict[str, str], Dict[str, List[str]]]:
    """组合前置显存就绪检查与 JSON / Multipart 双协议请求解析。"""
    await ensure_model_ready_unless_idempotent(request, model_id)
    return await parse_dual_request(
        request,
        schema_cls,
        file_fields=file_fields,
        multi_file_fields=multi_file_fields,
    )

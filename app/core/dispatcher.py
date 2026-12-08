"""六模型唯一统一推理分发管线 dispatch_inference（收口准入预检、幂等复核、双模解析、入参脱敏、临时文件清理与同步/异步派工）。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Type

from fastapi import Request, Response, status
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from app.auth import build_base_url
from app.core.media import cleanup_temp_files, parse_dual_request
from app.core.task_manager import idempotency_key, task_manager
from app.core.vram_manager import vram_manager


@dataclass
class InferencePlan:
    """由各模型路由轻量组装的差异化执行计划。"""

    is_sync: bool
    summary: Dict[str, Any]
    request_details: Dict[str, Any]
    runner: Callable[[str, str], Dict[str, Any]]
    format_sync_response: Optional[Callable[[Dict[str, Any]], Any]] = None


async def ensure_model_ready_unless_idempotent(request: Request, model_id: str) -> None:
    """在接收与落盘大型媒体载荷前先校验幂等键或显存驻留态，未就绪立即返回 409。"""
    key = idempotency_key(request)
    if not key or not await run_in_threadpool(task_manager.known_key, key):
        await run_in_threadpool(vram_manager.require_ready, model_id)


async def dispatch_inference(
    *,
    request: Request,
    response: Optional[Response],
    model_id: str,
    endpoint: str,
    prepare: Callable[[Any, Dict[str, str], Dict[str, List[str]]], InferencePlan],
    schema_cls: Optional[Type[BaseModel]] = None,
    parsed_req: Optional[Any] = None,
    file_fields: Optional[Dict[str, str]] = None,
    multi_file_fields: Optional[Dict[str, str]] = None,
) -> Any:
    """
    六模型唯一推理调度管线：
    1. 前置幂等复核与 GPU 显存就绪拦截；
    2. 支持双模（JSON + Multipart）解析或直接复用纯 JSON Pydantic 请求对象；
    3. 执行模型轻量 `prepare` 钩子；若校验抛错，立即清理本次已落盘的临时上传文件；
    4. 按 `plan.is_sync` 分发至 `task_manager.record_sync` 或 `task_manager.submit`（全量持久化至 PostgreSQL）。
    """
    await ensure_model_ready_unless_idempotent(request, model_id)

    single_files: Dict[str, str] = {}
    multi_files: Dict[str, List[str]] = {}
    if parsed_req is not None:
        req_obj = parsed_req
    else:
        if schema_cls is None:
            raise ValueError("schema_cls 与 parsed_req 必须至少提供其一")
        req_obj, single_files, multi_files = await parse_dual_request(
            request,
            schema_cls,
            file_fields=file_fields,
            multi_file_fields=multi_file_fields,
        )

    all_temp_files: List[str] = list(single_files.values())
    for flist in multi_files.values():
        all_temp_files.extend(flist)

    try:
        plan = prepare(req_obj, single_files, multi_files)
    except Exception:
        if all_temp_files:
            cleanup_temp_files(all_temp_files)
        raise

    base_url = build_base_url(request)
    if plan.is_sync:
        result = await run_in_threadpool(
            lambda: task_manager.record_sync(
                model_id,
                lambda tid: plan.runner(tid, base_url),
                plan.summary,
                endpoint,
                plan.request_details,
                base_url,
                explicit_uploads=all_temp_files,
            )
        )
        if plan.format_sync_response is not None:
            return plan.format_sync_response(result)
        return result

    if response is not None:
        response.status_code = status.HTTP_202_ACCEPTED
    return await run_in_threadpool(
        lambda: task_manager.submit(
            model=model_id,
            fn=lambda tid: plan.runner(tid, base_url),
            params_summary=plan.summary,
            base_url=base_url,
            endpoint=endpoint,
            request_details=plan.request_details,
            explicit_uploads=all_temp_files,
        )
    )

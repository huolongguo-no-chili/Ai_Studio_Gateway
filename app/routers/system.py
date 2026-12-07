"""系统级管理、显存/系统内存双层调度、异步任务与文件下载路由。"""

from __future__ import annotations

import uuid
from functools import partial
import mimetypes
import os
import time
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse

from app.auth import (
    build_base_url,
    verify_api_key,
    verify_read,
    issue_session,
    scoped_url,
    refresh_result_urls,
)
from app.config import settings
from app.core.model_cache import disk_sync_manager
from app.core.task_manager import task_manager
from app.core.vram_manager import vram_manager
from app.errors import GatewayError
from app.schemas.common import (
    DiskClearRequest,
    DiskSyncRequest,
    ModelsListResponse,
    ModelStatusItem,
    RamPreloadRequest,
    RamUnloadRequest,
    SystemHealthResponse,
    TaskInfoResponse,
    VramPreloadRequest,
    VramUnloadRequest,
)

APP_START_TIME = time.time()
BOOT_ID = os.getenv("AI_STUDIO_BOOT_ID") or uuid.uuid4().hex
APP_VERSION = "4.0.0"

router = APIRouter(prefix="/api/v1", tags=["System"])


@router.post("/system/session")
async def console_session(request: Request, response: Response):
    issue_session(request, response)
    return {"authenticated": True}


@router.delete("/system/session")
async def end_session(response: Response):
    response.delete_cookie("gateway_session", path="/api/v1")
    return {"authenticated": False}


@router.get("/system/health/ping")
@router.get("/system/ready")
async def readiness():
    return {
        "status": "ok",
        "boot_id": BOOT_ID,
        "commit": os.getenv("AI_STUDIO_COMMIT", "local"),
        "version": APP_VERSION,
    }


@router.get("/system/health", response_model=SystemHealthResponse, dependencies=[Depends(verify_api_key)])
async def system_health(
    refresh: bool = Query(default=False, description="是否跳过微缓存强制读取实时显存/内存"),
) -> Dict[str, Any]:
    """查询 GPU 显存、系统内存（RAM）、驻留模型、后台装卸进度与任务队列实时状态。"""
    snap = await run_in_threadpool(vram_manager.get_status_snapshot, refresh)
    q = task_manager.queue_metrics()
    return {
        "status": "ok",
        "version": APP_VERSION,
        "boot_id": BOOT_ID,
        "uptime_sec": round(time.time() - APP_START_TIME, 1),
        "cuda_available": snap["cuda_available"],
        "gpu_name": snap["gpu_name"],
        "vram_used_gb": snap["vram_used_gb"],
        "vram_free_gb": snap["vram_free_gb"],
        "vram_total_gb": snap["vram_total_gb"],
        "vram_utilization_pct": snap["vram_utilization_pct"],
        "gpu_utilization_pct": snap.get("gpu_utilization_pct", 0.0),
        "ram_used_gb": snap["ram_used_gb"],
        "ram_free_gb": snap["ram_free_gb"],
        "ram_total_gb": snap["ram_total_gb"],
        "ram_utilization_pct": snap["ram_utilization_pct"],
        "disk_used_gb": snap.get("disk_used_gb", 0.0),
        "disk_free_gb": snap.get("disk_free_gb", 0.0),
        "disk_total_gb": snap.get("disk_total_gb", 0.0),
        "disk_utilization_pct": snap.get("disk_utilization_pct", 0.0),
        "resident_model": snap["resident_model"],
        "resident_since": snap["resident_since"],
        "vram_models": snap.get("vram_models", []),
        "ram_models": snap["ram_models"],
        "model_states": snap.get("model_states", {}),
        "busy": snap["busy"],
        "active_model": snap["active_model"],
        "busy_detail": snap.get("busy_detail"),
        "busy_progress_pct": snap.get("busy_progress_pct"),
        "resource_op": snap["resource_op"],
        "disk_ops": snap.get("disk_ops", {}),
        "subservices": snap.get("subservices", {}),
        "queue_length": q["queued"],
        "running_tasks": q["running"],
        "total_tasks": q["total"],
    }


def _collect_models_list(force_disk_refresh: bool) -> Dict[str, Any]:
    real_states = vram_manager.reconcile_all_states(force=force_disk_refresh)
    resident = vram_manager.resident_model
    vram_models = [m for m, v in real_states.items() if v["in_vram"]]
    ram_models = [m for m, v in real_states.items() if v["in_ram"]]
    items: List[ModelStatusItem] = []
    for model_id, spec in settings.model_specs.items():
        disk = disk_sync_manager.source_status(model_id, refresh=force_disk_refresh)
        local_st = disk_sync_manager.check_local_disk_status(model_id, force=force_disk_refresh)
        st = real_states.get(model_id, {})
        in_vram = bool(st.get("in_vram", model_id in vram_models))
        in_ram = bool(st.get("in_ram", model_id in ram_models)) and not in_vram
        device_detail = str(
            st.get("device_detail") or ("vram" if in_vram else ("ram" if in_ram else "unloaded"))
        )
        items.append(
            ModelStatusItem(
                id=spec.id,
                name=spec.name,
                repo=spec.repo,
                category=spec.category,
                endpoint=spec.endpoint,
                default_async=spec.default_async,
                vram_hint_gb=spec.vram_hint_gb,
                ram_hint_gb=spec.ram_hint_gb,
                isolated_venv=spec.isolated_venv,
                disk_ready=bool(disk.get("disk_ready")),
                drive_checked=local_st["drive_checked"],
                evidence=st,
                update_available=local_st.get("update_available"),
                drive_ready=bool(local_st["drive_ready"]),
                local_disk_ready=bool(local_st["local_disk_ready"]),
                needs_disk_sync=bool(local_st["needs_sync"]),
                local_cached_gb=float(local_st["local_cached_gb"]),
                total_size_gb=float(local_st["total_size_gb"]),
                disk_sync=local_st["sync"],
                resident=in_vram,
                in_vram=in_vram,
                in_ram=in_ram,
                device_detail=device_detail,
                model_dir=str(spec.directory),
                missing_files=list(disk.get("missing_files", [])),
            )
        )
    return {
        "resident_model": resident,
        "vram_models": vram_models,
        "ram_models": ram_models,
        "models": items,
    }


@router.get("/system/models", response_model=ModelsListResponse, dependencies=[Depends(verify_api_key)])
async def list_models(
    refresh: bool = Query(default=False, description="是否跳过 60s 磁盘缓存重新扫描云盘权重"),
) -> Dict[str, Any]:
    """返回全部 6 个模型的元数据、磁盘落盘状态与显存/内存驻留状态（不阻塞主事件循环）。"""
    return await run_in_threadpool(_collect_models_list, refresh)


@router.post("/system/disk/sync", dependencies=[Depends(verify_api_key)])
async def sync_model_to_disk(req: DiskSyncRequest, response: Response) -> Dict[str, Any]:
    """手动触发将指定模型从 Google Drive 云盘高速并发拉取到本地 SSD 磁盘（202 异步 + 进度轮询）。"""
    response.status_code = status.HTTP_202_ACCEPTED
    return await run_in_threadpool(disk_sync_manager.start_sync, req.model)


@router.post("/system/disk/cancel", dependencies=[Depends(verify_api_key)])
async def cancel_model_disk_sync(req: DiskSyncRequest) -> Dict[str, Any]:
    """取消正在进行的模型云盘到本地磁盘拉取（保留已落盘文件，支持续传）。"""
    return await run_in_threadpool(disk_sync_manager.cancel_sync, req.model, req.op_id)


@router.post("/system/disk/clear", dependencies=[Depends(verify_api_key)])
async def clear_model_disk_cache(req: Optional[DiskClearRequest] = None) -> Dict[str, Any]:
    """手动清理指定模型或全部模型的本地高速 SSD 磁盘缓存（绝不删除云盘源文件）。"""
    target = req.model if req is not None else None
    return await run_in_threadpool(disk_sync_manager.clear_local_cache, target, req.op_id if req else None)


@router.post("/system/vram/unload", dependencies=[Depends(verify_api_key)])
async def vram_unload(response: Response, req: Optional[VramUnloadRequest] = None) -> Dict[str, Any]:
    """手动卸载指定模型的 GPU 显存，或释放全部 GPU 显存。"""
    target = req.model if req is not None else None
    keep_in_ram = req.keep_in_ram if req is not None else None
    if req is not None and req.async_mode:
        response.status_code = status.HTTP_202_ACCEPTED
        return await run_in_threadpool(vram_manager.start_async_op, "unload_vram", target, keep_in_ram)
    ticket = task_manager.enqueue_resource(
        partial(vram_manager.unload, target, keep_in_ram),
        [target] if target else sorted(settings.model_specs),
    )
    return await run_in_threadpool(ticket.result)


@router.post("/system/vram/preload", dependencies=[Depends(verify_api_key)])
async def vram_preload(req: VramPreloadRequest, response: Response) -> Dict[str, Any]:
    """手动预热加载指定模型至 GPU 显存。"""
    if req.async_mode:
        response.status_code = status.HTTP_202_ACCEPTED
        return await run_in_threadpool(vram_manager.start_async_op, "preload_vram", req.model)
    ticket = task_manager.enqueue_resource(partial(vram_manager.preload, req.model), [req.model])
    return await run_in_threadpool(ticket.result)


@router.post("/system/ram/preload", dependencies=[Depends(verify_api_key)])
async def ram_preload(req: RamPreloadRequest, response: Response) -> Dict[str, Any]:
    """手动将指定模型入驻（或从 GPU 显存撤回至）系统内存（CPU RAM，0 显存占用）。"""
    if req.async_mode:
        response.status_code = status.HTTP_202_ACCEPTED
        return await run_in_threadpool(vram_manager.start_async_op, "preload_ram", req.model)
    ticket = task_manager.enqueue_resource(partial(vram_manager.preload_ram, req.model), [req.model])
    return await run_in_threadpool(ticket.result)


@router.post("/system/ram/unload", dependencies=[Depends(verify_api_key)])
async def ram_unload(response: Response, req: Optional[RamUnloadRequest] = None) -> Dict[str, Any]:
    """手动卸载指定模型的系统内存（RAM），或清空全部系统内存缓存并归还操作系统。"""
    target = req.model if req is not None else None
    if req is not None and req.async_mode:
        response.status_code = status.HTTP_202_ACCEPTED
        return await run_in_threadpool(vram_manager.start_async_op, "unload_ram", target)
    ticket = task_manager.enqueue_resource(
        partial(vram_manager.unload_ram, target), [target] if target else sorted(settings.model_specs)
    )
    return await run_in_threadpool(ticket.result)


@router.get("/tasks", dependencies=[Depends(verify_api_key)])
async def list_tasks(
    request: Request,
    model: Optional[str] = Query(default=None, description="按模型 ID 过滤"),
    status: Optional[str] = Query(default=None, description="按任务状态过滤"),
    active: bool = False,
    cursor: Optional[str] = None,
    limit: int = Query(default=50, ge=1, le=200, description="最大返回条数"),
) -> Dict[str, Any]:
    """查询异步任务列表。"""
    base_url = build_base_url(request)
    position = None
    if cursor:
        try:
            ts, tid = cursor.split(":", 1)
            position = (float(ts), tid)
        except ValueError as exc:
            raise GatewayError("invalid_cursor", "无效游标", status_code=400) from exc
    items = task_manager.list_tasks(
        model=model, status=status, active=active, cursor=position, limit=limit + 1, base_url=base_url
    )
    page = items[:limit]
    return {
        "tasks": page,
        "count": len(page),
        "next_cursor": (str(page[-1]["created_at"]) + ":" + page[-1]["task_id"])
        if len(items) > limit
        else None,
    }


@router.get(
    "/tasks/{task_id}",
    response_model=TaskInfoResponse,
    dependencies=[Depends(verify_read)],
)
async def get_task(task_id: str, request: Request) -> Dict[str, Any]:
    """查询单个异步任务的实时状态与执行结果。"""
    base_url = build_base_url(request)
    task = task_manager.get(task_id, base_url=base_url)
    if (expiry := getattr(request.state, "scope_expires", None)) is not None:
        task["poll_url"] = scoped_url(base_url, "tasks", task_id, expiry)
        task["result"] = refresh_result_urls(task.get("result"), base_url, expiry)
    if task["status"] == "running":
        task["progress"] = vram_manager.get_task_progress(task_id)
    return task


@router.post(
    "/tasks/{task_id}/cancel",
    response_model=TaskInfoResponse,
    dependencies=[Depends(verify_api_key)],
)
async def cancel_task(task_id: str, request: Request) -> Dict[str, Any]:
    """手动停止排队中或运行中的任务。"""
    base_url = build_base_url(request)
    return task_manager.cancel(task_id, base_url=base_url)


@router.delete("/tasks/{task_id}", dependencies=[Depends(verify_api_key)])
async def delete_task(
    task_id: str,
    delete_files: bool = Query(default=False, description="是否同时删除该任务生成的输出文件"),
) -> Dict[str, Any]:
    """清理已完成或失败的任务记录。"""
    return task_manager.delete(task_id, delete_files=delete_files)


@router.head("/files/{filename}", include_in_schema=False, dependencies=[Depends(verify_read)])
@router.get("/files/{filename}", dependencies=[Depends(verify_read)])
async def download_file(filename: str) -> FileResponse:
    """带鉴权的产物文件下载与媒体流播放接口（支持 Range 请求）。"""
    safe_name = os.path.basename(filename)
    if safe_name.startswith(".") or not safe_name or safe_name != filename or ".." in filename:
        raise GatewayError("invalid_filename", "非法文件名", status_code=400)
    settings.ensure_runtime_dirs()
    file_path = settings.output_dir / safe_name
    if task_manager.is_publishing(safe_name) or file_path.is_symlink() or not file_path.is_file():
        raise GatewayError("file_not_found", f"文件不存在: {safe_name}", status_code=404)
    media_type, _ = mimetypes.guess_type(str(file_path))
    return FileResponse(
        path=str(file_path),
        filename=safe_name,
        media_type=media_type or "application/octet-stream",
    )

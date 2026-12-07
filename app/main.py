"""AI Studio Gateway FastAPI 应用主入口。"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from app.config import settings
from app.core.task_manager import task_manager
from app.errors import register_exception_handlers
from app.routers import (
    bs_roformer,
    flux3_klein,
    hy_mt3,
    minimax_h3,
    qwen3_aligner,
    qwen3_asr,
    system,
)

# 导入全部服务以完成 VRAMManager 生命周期钩子注册
from app.services import (  # noqa: F401
    bs_roformer as _svc_roformer,
    flux3_klein as _svc_flux,
    hy_mt3 as _svc_mt,
    minimax_h3 as _svc_h3,
    qwen3_asr_client as _svc_asr,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    from app.core.model_cache import disk_sync_manager

    settings.ensure_runtime_dirs()
    with disk_sync_manager.exclusive_runtime():
        disk_sync_manager.recover()
        task_manager.open_ledger(settings.tmp_dir / "tasks.sqlite3")
        try:
            yield
        finally:
            task_manager.shutdown()
            _svc_asr.qwen3_asr_client.stop_daemon()
            _svc_h3.minimax_h3_service.stop_owned_process()


def create_app() -> FastAPI:
    application = FastAPI(
        title="AI Studio Gateway",
        version=system.APP_VERSION,
        description="多模态 AI 模型可视化调度与标准 REST API 网关平台",
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.middleware("http")
    async def no_stale_console_cache(request: Request, call_next):
        from app.core.task_manager import request_resources, discard_paths, idempotency_key

        bag = {"uploads": [], "key": idempotency_key(request)}
        token = request_resources.set(bag)
        try:
            response = await call_next(request)
        finally:
            discard_paths(bag["uploads"])
            request_resources.reset(token)
        response.headers["Referrer-Policy"] = "no-referrer"
        path = request.url.path
        if path.startswith("/api/"):
            response.headers["Cache-Control"] = "private, no-store"
        if path == "/" or path.startswith("/assets/"):
            response.headers["Cache-Control"] = "no-cache"
        return response

    register_exception_handlers(application)

    # 注册系统公共接口与 6 个独立模型接口
    application.include_router(system.router)
    application.include_router(minimax_h3.router)
    application.include_router(flux3_klein.router)
    application.include_router(hy_mt3.router)
    application.include_router(qwen3_asr.router)
    application.include_router(qwen3_aligner.router)
    application.include_router(bs_roformer.router)

    if settings.static_dir.exists():
        application.mount(
            "/assets",
            StaticFiles(directory=str(settings.static_dir)),
            name="assets",
        )

    @application.get("/", include_in_schema=False)
    async def serve_console():
        index_path = settings.static_dir / "index.html"
        if not index_path.exists():
            return HTMLResponse("<h3>Console not found</h3>", status_code=404)
        return FileResponse(str(index_path), media_type="text/html; charset=utf-8")

    return application


app = create_app()

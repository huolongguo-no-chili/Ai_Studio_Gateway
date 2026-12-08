"""AI Studio Gateway FastAPI 应用主入口（PostgreSQL 规范化持久化 + Vue 3 SPA 托管）。"""

from __future__ import annotations

from contextlib import asynccontextmanager
import json
import logging
import mimetypes
import os
from pathlib import Path
from typing import AsyncIterator

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse

from app.config import settings
from app.core.task_manager import task_manager
from app.core.vram_manager import vram_manager
from app.errors import GatewayError, register_exception_handlers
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
logger = logging.getLogger("gateway.main")


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    from app.core.model_cache import disk_sync_manager, get_cache_root
    from app.workers.disk_transfer import atomic_json, read_json

    settings.ensure_runtime_dirs()
    with disk_sync_manager.exclusive_runtime():
        disk_sync_manager.recover()
        ledger_target = settings.database_url or (settings.tmp_dir / "tasks.sqlite3")
        node_info = {"gpu_name": "CPU", "vram_total_gb": 0.0, "ram_total_gb": 0.0}
        try:
            gpu = vram_manager.get_gpu_stats(force=True)
            ram = vram_manager.get_ram_stats(force=True)
            public_origin = os.environ.get("AI_STUDIO_PUBLIC_ORIGIN", "").strip() or None
            if not public_origin:
                origin_file = os.environ.get("AI_STUDIO_PUBLIC_ORIGIN_FILE", "").strip()
                if origin_file and Path(origin_file).is_file():
                    raw_origin = Path(origin_file).read_text(encoding="utf-8", errors="ignore").strip()
                    if raw_origin.startswith("{"):
                        try:
                            parsed_origin = json.loads(raw_origin).get("public_origin")
                            public_origin = str(parsed_origin).strip() if parsed_origin else None
                        except ValueError:
                            public_origin = None
                    else:
                        public_origin = raw_origin or None
            node_info = dict(
                gpu_name=str(gpu.get("gpu_name") or "CPU"),
                vram_total_gb=float(gpu.get("vram_total_gb") or 0.0),
                ram_total_gb=float(ram.get("ram_total_gb") or 0.0),
                public_origin=public_origin,
                app_version=system.APP_VERSION,
                git_commit=os.environ.get("AI_STUDIO_COMMIT", "local"),
            )
        except Exception:
            logger.warning("启动登记算力节点信息失败", exc_info=True)
        # 在独占同一 SSD 后，才可判定这个运行目录的上一任进程已退出。
        boot_file = get_cache_root() / ".gateway-boot.json"
        previous_boot = read_json(boot_file).get("boot_id")
        task_manager.open_ledger(
            ledger_target, boot_id=system.BOOT_ID, previous_boot_id=previous_boot, node_info=node_info,
        )
        try:
            atomic_json(boot_file, {"boot_id": system.BOOT_ID})
            yield
        finally:
            task_manager.shutdown()
            _svc_asr.qwen3_asr_client.stop_daemon()
            _svc_h3.minimax_h3_service.stop_owned_process()


def _resolve_frontend_root() -> Path:
    if (settings.frontend_dist_dir / "index.html").is_file():
        return settings.frontend_dist_dir
    return settings.static_dir


def _safe_static_file(root: Path, rel_path: str) -> Path | None:
    parts = [p for p in rel_path.split("/") if p]
    if not parts or any(p == ".." or p.startswith(".") for p in parts):
        return None
    try:
        resolved_root = root.resolve()
        candidate = (resolved_root / rel_path).resolve()
        if candidate.is_relative_to(resolved_root) and candidate.is_file() and not candidate.is_symlink():
            return candidate
    except OSError:
        return None
    return None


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
        from app.core.task_manager import discard_paths, idempotency_key, request_resources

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
        else:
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

    @application.api_route(
        "/api/{api_tail:path}",
        methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"],
        include_in_schema=False,
    )
    async def unknown_api_endpoint(api_tail: str):
        raise GatewayError("not_found", f"接口不存在: /api/{api_tail}", status_code=404)

    @application.get("/", include_in_schema=False)
    async def serve_console_root():
        root = _resolve_frontend_root()
        index_path = root / "index.html"
        if not index_path.is_file():
            return HTMLResponse("<h3>Console dist not built yet</h3>", status_code=404)
        return FileResponse(str(index_path), media_type="text/html; charset=utf-8")

    @application.get("/{full_path:path}", include_in_schema=False)
    async def serve_spa_or_static(full_path: str):
        root = _resolve_frontend_root()
        static_file = _safe_static_file(root, full_path)
        if static_file is not None:
            media_type, _ = mimetypes.guess_type(str(static_file))
            return FileResponse(str(static_file), media_type=media_type)
        index_path = root / "index.html"
        if index_path.is_file():
            return FileResponse(str(index_path), media_type="text/html; charset=utf-8")
        return HTMLResponse("<h3>Console dist not built yet</h3>", status_code=404)

    return application


app = create_app()

"""统一结构化错误定义与 FastAPI 异常处理器。"""

from __future__ import annotations

import logging
from typing import Any, Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

logger = logging.getLogger("gateway.errors")


def sanitize_details(details: Optional[Any]) -> Optional[Any]:
    """确保异常详情（含 Pydantic v2 ctx 中的 ValueError）100% 可 JSON 序列化。"""
    if details is None:
        return None
    return jsonable_encoder(
        details,
        custom_encoder={BaseException: lambda e: str(e)},
    )


class GatewayError(Exception):
    """网关业务与基础设施统一异常。"""

    def __init__(
        self,
        code: str,
        message: str,
        status_code: int = 400,
        details: Optional[Any] = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details


def format_error_body(
    code: str, message: str, details: Optional[Any] = None
) -> dict[str, Any]:
    """生成符合统一契约的错误响应体。"""
    return {
        "error": {
            "code": code,
            "message": message,
            "details": sanitize_details(details),
        }
    }


def register_exception_handlers(app: FastAPI) -> None:
    """向 FastAPI 应用注册全局异常拦截器。"""

    @app.exception_handler(GatewayError)
    async def handle_gateway_error(_request: Request, exc: GatewayError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=format_error_body(exc.code, exc.message, exc.details),
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content=format_error_body(
                code="validation_error",
                message="请求参数校验失败",
                details=exc.errors(),
            ),
        )

    @app.exception_handler(HTTPException)
    async def handle_http_exception(_request: Request, exc: HTTPException) -> JSONResponse:
        code_map = {
            400: "bad_request",
            401: "unauthorized",
            403: "forbidden",
            404: "not_found",
            409: "conflict",
            413: "payload_too_large",
            422: "validation_error",
            429: "rate_limited",
            500: "internal_error",
            503: "service_unavailable",
        }
        code = code_map.get(exc.status_code, f"http_{exc.status_code}")
        message = exc.detail if isinstance(exc.detail, str) else "请求处理失败"
        details = None if isinstance(exc.detail, str) else exc.detail
        return JSONResponse(
            status_code=exc.status_code,
            content=format_error_body(code, message, details),
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(_request: Request, exc: Exception) -> JSONResponse:
        logger.exception("未捕获的服务器内部异常: %s", exc.__class__.__name__)
        return JSONResponse(
            status_code=500,
            content=format_error_body(
                code="internal_error",
                message="服务器内部错误，请查看网关日志",
                details=None,
            ),
        )

"""统一 API Key 鉴权依赖与反向代理 URL 构建工具。"""

from __future__ import annotations

import hmac
from typing import Optional

from fastapi import Header, Query, Request

from app.config import settings
from app.errors import GatewayError


def extract_token(
    x_api_key: Optional[str] = None,
    authorization: Optional[str] = None,
    api_key: Optional[str] = None,
) -> Optional[str]:
    """按优先级从 Header X-API-Key、Authorization Bearer、Query api_key 提取令牌。"""
    if x_api_key:
        return x_api_key.strip()
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    if api_key:
        return api_key.strip()
    return None


def verify_api_key(
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
    authorization: Optional[str] = Header(default=None, alias="Authorization"),
    api_key: Optional[str] = Query(default=None, alias="api_key"),
) -> str:
    """FastAPI 鉴权依赖：兼容 Header 与 Query 参数。"""
    token = extract_token(x_api_key=x_api_key, authorization=authorization, api_key=api_key)
    expected = settings.api_key
    if not token or not hmac.compare_digest(token, expected):
        raise GatewayError(
            code="unauthorized",
            message="API Key 无效或缺失",
            status_code=401,
        )
    return token


def build_base_url(request: Request) -> str:
    """动态识别反向代理（如 Cloudflare Tunnel）的公网根地址，杜绝硬编码域名。"""
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme or "http"
    proto = proto.split(",")[0].strip()
    host = (
        request.headers.get("x-forwarded-host")
        or request.headers.get("host")
        or request.url.netloc
    )
    host = host.split(",")[0].strip()
    return f"{proto}://{host}"


def build_file_url(base_url: str, filename: str, include_key: bool = True) -> str:
    """生成带鉴权的产物访问地址。"""
    url = f"{base_url.rstrip('/')}/api/v1/files/{filename}"
    if include_key:
        return f"{url}?api_key={settings.api_key}"
    return url

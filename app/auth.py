"""统一 API Key 鉴权依赖与反向代理 URL 构建工具。"""

from __future__ import annotations

import hashlib
import hmac
import json
from pathlib import Path
import os
import re
import time
from urllib.parse import quote, urlencode, urlsplit

from fastapi import Request
from app.config import settings
from app.errors import GatewayError


def _header_key(request):
    token = request.headers.get("x-api-key", "")
    auth = request.headers.get("authorization", "")
    if not token and auth.lower().startswith("bearer "):
        token = auth[7:].strip()
    if not (settings.api_key and token and hmac.compare_digest(token.encode(), settings.api_key.encode())):
        raise GatewayError("unauthorized", "请在控制台填写有效的管理密钥", status_code=401)
    return token


def verify_api_key(request: Request):
    return _header_key(request)


def public_origin():
    origin = os.getenv("AI_STUDIO_PUBLIC_ORIGIN", "").strip().rstrip("/")
    if not origin and (file := os.getenv("AI_STUDIO_PUBLIC_ORIGIN_FILE")):
        try:
            record = json.loads(Path(file).read_bytes())
            if record.get("boot") == os.getenv("AI_STUDIO_BOOT_ID"):
                raw_origin = record.get("public_origin")
                origin = str(raw_origin).strip().rstrip("/") if raw_origin else ""
        except (OSError, ValueError):
            pass
    parsed = urlsplit(origin)
    if (
        parsed.scheme in ("https", "http")
        and parsed.hostname
        and not (parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path)
    ):
        return origin
    return ""


_TRYCLOUDFLARE_RE = re.compile(r"^[a-z0-9-]+\.trycloudflare\.com$")


def build_base_url(request: Request):
    origin = public_origin()
    if origin:
        return origin
    forwarded_hosts = {
        host.strip().lower()
        for host in os.getenv("AI_STUDIO_TRUSTED_PROXY_HOSTS", "").split(",")
        if host.strip()
    }
    peer = request.client.host if request.client else ""
    local = {"localhost", "127.0.0.1", "::1"}
    if peer in local:
        host = request.headers.get("x-forwarded-host", "").split(",")[0].strip().lower()
        proto = request.headers.get("x-forwarded-proto", "").split(",")[0].strip()
        if proto in ("https", "http") and (
            host in forwarded_hosts or (proto == "https" and bool(_TRYCLOUDFLARE_RE.match(host)))
        ):
            return f"{proto}://{host}"
        if request.url.hostname in local:
            return str(request.base_url).rstrip("/")
    elif not request.headers.get("x-forwarded-host") and request.url.scheme in ("http", "https") and request.url.hostname:
        return str(request.base_url).rstrip("/")
    return ""


def _signature(kind, name, expires, *, legacy=False):
    data = (
        f"{name}:{expires}" if kind == "files" and not legacy else f"read/v1/{kind}/{expires}/{name}"
    ).encode()
    return hmac.new(settings.api_key.encode(), data, hashlib.sha256).hexdigest()


_READ_TTL = {"files": 7200, "tasks": 900}


def scoped_url(base_url, kind, name, expires=None):
    deadline = int(time.time()) + _READ_TTL[kind]
    expires = min(deadline, expires) if expires is not None else deadline
    path = f"{(base_url or '').rstrip('/')}/api/v1/{kind}/{quote(name, safe='')}"
    if not settings.api_key:
        return path
    return path + "?" + urlencode(dict(exp=expires, sig=_signature(kind, name, expires)))


def verify_read(request: Request):
    if request.headers.get("x-api-key") or request.headers.get("authorization"):
        return verify_api_key(request)
    params = request.path_params
    kind, name = ("files", params["filename"]) if "filename" in params else ("tasks", params["task_id"])
    expires = request.query_params.get("exp", request.query_params.get("expires", ""))
    sig = request.query_params.get("sig", "")
    if not (
        request.method in ("GET", "HEAD")
        and settings.api_key
        and expires.isascii()
        and expires.isdecimal()
        and len(expires) <= 12
        and int(time.time()) <= int(expires) <= int(time.time()) + _READ_TTL[kind]
        and (
            hmac.compare_digest(sig.encode(), _signature(kind, name, expires).encode())
            or (
                kind == "files"
                and hmac.compare_digest(sig.encode(), _signature(kind, name, expires, legacy=True).encode())
            )
        )
    ):
        raise GatewayError("unauthorized", "只读链接无效或已过期，请刷新任务详情", status_code=401)
    request.state.scope_expires = int(expires)


def build_file_url(base_url, filename, include_key=True):
    return (
        scoped_url(base_url, "files", filename)
        if include_key
        else f"{base_url}/api/v1/files/{quote(filename, safe='')}"
    )


def refresh_result_urls(result, base_url, expires=None, *, for_storage=False):
    if isinstance(result, list):
        return [refresh_result_urls(item, base_url, expires, for_storage=for_storage) for item in result]
    if not isinstance(result, dict):
        return result
    out = {k: refresh_result_urls(v, base_url, expires, for_storage=for_storage) for k, v in result.items()}
    if isinstance(out.get("filename"), str):
        for key in ("url", "video_url", "download_url"):
            if key in out:
                if not for_storage and out[key] is None:
                    continue
                out[key] = (
                    build_file_url("", out["filename"], include_key=False)
                    if for_storage
                    else scoped_url(
                        base_url if base_url is not None else public_origin(),
                        "files",
                        out["filename"],
                        expires,
                    )
                )
    return out

"""统一媒体输入解析（文件上传 / 公网 URL / Base64）与双协议请求解析（JSON / Multipart）。"""

from __future__ import annotations

import base64
import binascii
import ipaddress
import json
import mimetypes
import os
import re
import socket
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Type, TypeVar
from urllib.parse import urljoin, urlparse

import requests
from fastapi import Request
from pydantic import BaseModel, ValidationError
from starlette.datastructures import UploadFile as StarletteUploadFile

from app.config import settings
from app.errors import GatewayError

T = TypeVar("T", bound=BaseModel)

DATA_URI_RE = re.compile(r"^data:(?P<mime>[\w/+.-]+)(?:;charset=[^;]+)?;base64,(?P<data>.+)$", re.DOTALL)

MIME_EXT_MAP = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "audio/mpeg": ".mp3",
    "audio/mp3": ".mp3",
    "audio/flac": ".flac",
    "audio/mp4": ".m4a",
    "audio/x-m4a": ".m4a",
    "audio/ogg": ".ogg",
    "audio/webm": ".webm",
    "video/mp4": ".mp4",
    "video/webm": ".webm",
    "video/quicktime": ".mov",
}


def _guess_ext_from_mime(mime: Optional[str], default_ext: str) -> str:
    if not mime:
        return default_ext
    clean_mime = mime.split(";")[0].strip().lower()
    if clean_mime in MIME_EXT_MAP:
        return MIME_EXT_MAP[clean_mime]
    ext = mimetypes.guess_extension(clean_mime)
    return ext or default_ext


def _guess_ext_from_url(url: str, default_ext: str) -> str:
    parsed = urlparse(url)
    ext = os.path.splitext(parsed.path)[1].lower()
    if ext and len(ext) <= 6 and ext.startswith("."):
        return ext
    return default_ext


def _max_bytes() -> int:
    return settings.max_upload_mb * 1024 * 1024


def _media_temp_dir(task_id):
    if task_id:
        from app.core.task_manager import task_manager

        return task_manager.output_dir(task_id)
    settings.ensure_runtime_dirs()
    return settings.tmp_dir


def save_bytes_to_tmp(data: bytes, ext: str, task_id=None) -> str:
    """将字节内容安全落盘至临时目录。"""
    if len(data) > _max_bytes():
        raise GatewayError(
            code="payload_too_large",
            message=f"输入文件大小超过限制 ({settings.max_upload_mb} MB)",
            status_code=413,
        )
    settings.ensure_runtime_dirs()
    safe_ext = ext if ext.startswith(".") else f".{ext}"
    dst = _media_temp_dir(task_id) / f"{uuid.uuid4().hex}{safe_ext}"
    dst.write_bytes(data)
    return str(dst)


async def save_upload_file(upload: StarletteUploadFile, default_ext: str) -> str:
    """流式读取 UploadFile 并保存为临时文件。"""
    settings.ensure_runtime_dirs()
    ext = os.path.splitext(upload.filename or "")[1].lower()
    if not ext:
        ext = _guess_ext_from_mime(upload.content_type, default_ext)
    dst = settings.tmp_dir / f"{uuid.uuid4().hex}{ext}"
    total = 0
    limit = _max_bytes()
    from app.core.task_manager import register_upload

    register_upload(dst)
    try:
        with open(dst, "wb") as out:
            while True:
                chunk = await upload.read(1024 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > limit:
                    out.close()
                    if dst.exists():
                        dst.unlink()
                    raise GatewayError(
                        code="payload_too_large",
                        message=f"上传文件超过大小限制 ({settings.max_upload_mb} MB)",
                        status_code=413,
                    )
                out.write(chunk)
    except BaseException:
        dst.unlink(missing_ok=True)
        raise
    finally:
        await upload.close()
    return str(dst)


_MAX_REMOTE_REDIRECTS = 5
_BLOCKED_HOST_SUFFIXES = (".localhost", ".local", ".internal")
_BLOCKED_HOSTNAMES = frozenset({"localhost", "metadata.google.internal", "metadata"})


def _is_public_ip(raw_ip: str) -> bool:
    addr = ipaddress.ip_address(raw_ip.split("%", 1)[0])
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    return (
        addr.is_global
        and not addr.is_multicast
        and not addr.is_private
        and not addr.is_loopback
        and not addr.is_link_local
        and not addr.is_reserved
        and not addr.is_unspecified
    )


def _validate_remote_url(url: str) -> None:
    """校验远程媒体 URL，阻断回环、内网与云元数据地址（防止 SSRF 探测本机引擎或 GCP 元数据）。"""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise GatewayError("invalid_media_url", "远程媒体链接必须为有效的 http(s) 地址", status_code=400)
    if parsed.username or parsed.password:
        raise GatewayError("invalid_media_url", "远程媒体链接不允许包含账号或密码", status_code=400)
    host = parsed.hostname.rstrip(".").lower()
    if host in _BLOCKED_HOSTNAMES or host.endswith(_BLOCKED_HOST_SUFFIXES):
        raise GatewayError("invalid_media_url", "禁止拉取本机、内网或云元数据地址", status_code=400)
    try:
        ip_literal = ipaddress.ip_address(host.split("%", 1)[0])
    except ValueError:
        ip_literal = None
    if ip_literal is not None:
        if not _is_public_ip(host):
            raise GatewayError("invalid_media_url", "禁止拉取本机、内网或云元数据地址", status_code=400)
        return
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise GatewayError("media_download_failed", f"无法解析远程媒体域名: {exc}", status_code=400) from exc
    if not infos:
        raise GatewayError("media_download_failed", "远程媒体域名未解析到有效地址", status_code=400)
    for info in infos:
        sockaddr = info[4]
        if not sockaddr or not _is_public_ip(str(sockaddr[0])):
            raise GatewayError("invalid_media_url", "禁止拉取本机、内网或云元数据地址", status_code=400)


def _open_remote_media_stream(url: str) -> Tuple[requests.Response, str]:
    """逐跳校验重定向目标并打开远程媒体下载流。"""
    current_url = url
    for _ in range(_MAX_REMOTE_REDIRECTS + 1):
        _validate_remote_url(current_url)
        try:
            resp = requests.get(
                current_url,
                stream=True,
                timeout=settings.request_download_timeout,
                headers={"User-Agent": "AI-Studio-Gateway/5.0"},
                allow_redirects=False,
            )
        except requests.RequestException as exc:
            raise GatewayError(
                code="media_download_failed",
                message=f"下载远程媒体失败: {exc}",
                status_code=400,
            ) from exc
        if 300 <= resp.status_code < 400 and resp.headers.get("location"):
            next_url = urljoin(current_url, resp.headers["location"].strip())
            resp.close()
            current_url = next_url
            continue
        try:
            resp.raise_for_status()
        except requests.RequestException as exc:
            resp.close()
            raise GatewayError(
                code="media_download_failed",
                message=f"下载远程媒体失败: {exc}",
                status_code=400,
            ) from exc
        return resp, current_url
    raise GatewayError("media_download_failed", "远程媒体重定向次数过多", status_code=400)


def resolve_media_source(source: str, default_ext: str, task_id=None) -> str:
    """
    解析公网 URL、本地临时文件路径或 Base64 / Data URI 为本地临时文件路径。
    调用方负责在使用完成后清理返回的临时文件。
    """
    value = source.strip()
    if not value:
        raise GatewayError("invalid_media", "媒体输入不能为空", status_code=400)

    # 1. Data URI Base64
    match = DATA_URI_RE.match(value)
    if match:
        mime = match.group("mime")
        raw_b64 = re.sub(r"\s+", "", match.group("data"))
        if len(raw_b64) > ((_max_bytes() + 2) // 3) * 4:
            raise GatewayError("payload_too_large", "媒体超出大小限制", status_code=413)
        try:
            data = base64.b64decode(raw_b64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise GatewayError("invalid_base64", f"Base64 解码失败: {exc}", status_code=400)
        ext = _guess_ext_from_mime(mime, default_ext)
        return save_bytes_to_tmp(data, ext, task_id)

    # 2. HTTP / HTTPS URL
    if value.startswith("http://") or value.startswith("https://"):
        settings.ensure_runtime_dirs()
        resp, final_url = _open_remote_media_stream(value)

        dst = None
        try:
            ext = _guess_ext_from_mime(resp.headers.get("content-type"), "")
            ctype_low = (resp.headers.get("content-type") or "").split(";")[0].strip().lower()
            if ctype_low in ("text/html", "application/xhtml+xml"):
                raise GatewayError(
                    code="invalid_media_url",
                    message="远程 URL 返回的是 HTML 网页而非媒体直链，请检查链接地址",
                    status_code=400,
                )
            if not ext:
                ext = _guess_ext_from_url(final_url, default_ext)
            dst = _media_temp_dir(task_id) / f"{uuid.uuid4().hex}{ext}"
            total = 0
            limit = _max_bytes()
            with open(dst, "wb") as out:
                for chunk in resp.iter_content(chunk_size=1024 * 1024):
                    from app.core.task_manager import task_manager

                    task_manager.check_cancelled(task_id)
                    if not chunk:
                        continue
                    total += len(chunk)
                    if total > limit:
                        out.close()
                        if dst.exists():
                            dst.unlink()
                        raise GatewayError(
                            code="payload_too_large",
                            message=f"远程媒体大小超过限制 ({settings.max_upload_mb} MB)",
                            status_code=413,
                        )
                    out.write(chunk)
            return str(dst)
        except BaseException:
            if dst is not None:
                dst.unlink(missing_ok=True)
            raise
        finally:
            resp.close()

    # 3. 裸 Base64 字符串
    cleaned = re.sub(r"\s+", "", value)
    if len(cleaned) >= 16:
        if len(cleaned) > ((_max_bytes() + 2) // 3) * 4:
            raise GatewayError("payload_too_large", "媒体超出大小限制", status_code=413)
        try:
            data = base64.b64decode(cleaned, validate=True)
            return save_bytes_to_tmp(data, default_ext, task_id)
        except (binascii.Error, ValueError):
            pass

    raise GatewayError(
        code="invalid_media",
        message="无法识别的媒体输入，请提供文件上传、http(s) URL 或 Base64 编码",
        status_code=400,
    )


def cleanup_temp_files(paths: List[Optional[str]]) -> None:
    """安全删除一组临时文件。"""
    for path in paths:
        if not path:
            continue
        try:
            p = Path(path)
            if p.exists() and p.is_file():
                p.unlink()
        except OSError:
            pass


def _coerce_form_value(val: str) -> Any:
    """把 multipart 表单中的字符串智能还原为 JSON 对象、数组、空值或原字符串。"""
    stripped = val.strip()
    if stripped == "":
        return None
    if stripped.lower() == "null":
        return None
    if (stripped.startswith("{") and stripped.endswith("}")) or (
        stripped.startswith("[") and stripped.endswith("]")
    ):
        try:
            return json.loads(stripped)
        except json.JSONDecodeError:
            return val
    return val


async def parse_dual_request(
    request: Request,
    schema_cls: Type[T],
    file_fields: Optional[Dict[str, str]] = None,
    multi_file_fields: Optional[Dict[str, str]] = None,
) -> Tuple[T, Dict[str, str], Dict[str, List[str]]]:
    """
    同时支持 `application/json` 与 `multipart/form-data` 的双协议解析器。
    - `file_fields`: {表单文件字段名: 默认后缀}，例如 `{"file": ".wav"}`
    - `multi_file_fields`: {多文件字段名: 默认后缀}，例如 `{"reference_files": ".png"}`
    返回 `(validated_schema, saved_single_files, saved_multi_files)`。
    """
    content_type = (request.headers.get("content-type") or "").lower()
    saved_single: Dict[str, str] = {}
    saved_multi: Dict[str, List[str]] = {}
    raw_data: Dict[str, Any] = {}

    if "multipart/form-data" in content_type:
        form = await request.form()
        # 可选支持把完整 JSON 放在 payload 字段中，再由独立字段覆盖
        if "payload" in form and not isinstance(form["payload"], StarletteUploadFile):
            payload_str = str(form["payload"]).strip()
            if payload_str:
                try:
                    parsed_payload = json.loads(payload_str)
                    if isinstance(parsed_payload, dict):
                        raw_data.update(parsed_payload)
                except json.JSONDecodeError as exc:
                    raise GatewayError(
                        code="invalid_json",
                        message=f"payload 字段 JSON 格式无效: {exc}",
                        status_code=400,
                    )

        single_map = file_fields or {}
        multi_map = multi_file_fields or {}

        for key, value in form.multi_items():
            if key == "payload":
                continue
            if isinstance(value, StarletteUploadFile):
                if not value.filename and value.size == 0:
                    continue
                if key in multi_map:
                    path = await save_upload_file(value, multi_map[key])
                    saved_multi.setdefault(key, []).append(path)
                elif key in single_map:
                    path = await save_upload_file(value, single_map[key])
                    saved_single[key] = path
                else:
                    # 允许通用上传字段名落盘
                    path = await save_upload_file(value, ".bin")
                    saved_single[key] = path
            else:
                coerced = _coerce_form_value(str(value))
                if coerced is not None:
                    if key in raw_data:
                        existing = raw_data[key]
                        if isinstance(existing, list):
                            existing.append(coerced)
                        else:
                            raw_data[key] = [existing, coerced]
                    else:
                        raw_data[key] = coerced
    else:
        body_bytes = await request.body()
        if body_bytes:
            try:
                parsed = json.loads(body_bytes.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise GatewayError(
                    code="invalid_json",
                    message=f"请求体 JSON 解析失败: {exc}",
                    status_code=400,
                )
            if not isinstance(parsed, dict):
                raise GatewayError(
                    code="invalid_json",
                    message="请求体必须为 JSON 对象",
                    status_code=400,
                )
            raw_data = parsed

    try:
        validated = schema_cls.model_validate(raw_data)
    except ValidationError as exc:
        cleanup_temp_files(list(saved_single.values()) + [p for paths in saved_multi.values() for p in paths])
        raise GatewayError(
            code="validation_error",
            message="请求参数校验失败",
            status_code=422,
            details=exc.errors(),
        )

    return validated, saved_single, saved_multi


def build_dual_openapi_extra(
    schema_cls: Type[BaseModel],
    file_fields: Optional[Dict[str, str]] = None,
    multi_file_fields: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """为同时支持 JSON 与 Multipart 文件上传的端点生成标准 OpenAPI requestBody 文档。"""
    json_schema = schema_cls.model_json_schema()
    multipart_props: Dict[str, Any] = dict(json_schema.get("properties", {}))
    for field_name in file_fields or {}:
        multipart_props[field_name] = {
            "type": "string",
            "format": "binary",
            "description": f"上传文件字段 ({field_name})",
        }
    for field_name in multi_file_fields or {}:
        multipart_props[field_name] = {
            "type": "array",
            "items": {"type": "string", "format": "binary"},
            "description": f"多文件上传字段 ({field_name})",
        }

    return {
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {"schema": json_schema},
                "multipart/form-data": {
                    "schema": {
                        "type": "object",
                        "properties": multipart_props,
                    }
                },
            },
        }
    }

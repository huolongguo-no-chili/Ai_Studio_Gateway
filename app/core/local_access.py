"""Validate administrator credentials and provision per-instance private keys."""

import os
from pathlib import Path
import re
import secrets


def child_environment() -> dict[str, str]:
    """Child tools need runtime paths and boot metadata, never gateway credentials."""
    excluded = {"API_KEY", "DATABASE_URL", "DATABASE_DIRECT_URL"}
    return {name: value for name, value in os.environ.items() if name.upper() not in excluded}


def validate_api_key(raw: str) -> str:
    key = raw.strip()
    if len(key) < 32 or not key.isascii() or not key.isprintable():
        raise ValueError("管理密钥需要至少 32 个可打印的 ASCII 字符")
    if re.fullmatch(r"your-\d+-chars-minimum-admin-api-key", key, re.IGNORECASE):
        raise ValueError("请使用独立生成的随机管理密钥，禁止使用公开示例值")
    return key


def configure_local_key(host):
    if key := os.getenv("API_KEY"):
        os.environ["API_KEY"] = validate_api_key(key)
        return
    if host not in ("127.0.0.1", "localhost", "::1"):
        raise ValueError("监听非回环地址时请显式配置 API_KEY")
    folder = Path.home() / ".ai-studio-gateway"
    os.environ["API_KEY"] = private_key(folder / "local.key")


def read_private_key(path: Path) -> str:
    if path.is_symlink():
        raise ValueError("本地凭据路径是软链接")
    return validate_api_key(path.read_text(encoding="utf-8"))


def private_key(path: Path) -> str:
    path.parent.mkdir(mode=0o700, exist_ok=True)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return read_private_key(path)
    else:
        with os.fdopen(fd, "w") as stream:
            stream.write(secrets.token_urlsafe(32))
    return read_private_key(path)

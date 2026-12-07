"""Provision a private credential for the local loopback launcher."""

import os
from pathlib import Path
import secrets


def configure_local_key(host):
    if os.getenv("API_KEY"):
        return
    if host not in ("127.0.0.1", "localhost", "::1"):
        raise ValueError("监听非回环地址时请显式配置 API_KEY")
    folder = Path.home() / ".ai-studio-gateway"
    os.environ["API_KEY"] = private_key(folder / "local.key")


def private_key(path):
    path.parent.mkdir(mode=0o700, exist_ok=True)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        if path.is_symlink():
            raise ValueError("本地凭据路径是软链接")
    else:
        with os.fdopen(fd, "w") as stream:
            stream.write(secrets.token_urlsafe(32))
    key = path.read_text().strip()
    if len(key) < 32:
        raise ValueError("本地密钥文件不完整")
    return key

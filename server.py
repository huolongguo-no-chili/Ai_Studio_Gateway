"""向后兼容启动入口：支持 `uvicorn server:app` 与 `uvicorn app.main:app`。"""

from app.main import app  # noqa: F401

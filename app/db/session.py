"""SQLAlchemy 2.0 Engine 与连接池管理（兼容海外 PostgreSQL Supavisor/PgBouncer 与本地测试 SQLite）。"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, Union

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool

from app.config import normalize_db_url
from app.db.models import Base

logger = logging.getLogger("gateway.db")


def build_engine_and_session(target: Union[str, Path]) -> tuple[Engine, sessionmaker[Session], bool]:
    """
    根据传入的连接串或本地文件路径构建 SQLAlchemy Engine 与 Session 工厂。
    返回 (engine, session_factory, is_postgres)。
    """
    if target == ":memory:" or target == "sqlite:///:memory:" or target == "sqlite+pysqlite:///:memory:":
        engine = create_engine(
            "sqlite+pysqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=QueuePool,
            pool_size=1,
            max_overflow=0,
            future=True,
        )

        @event.listens_for(engine, "connect")
        def _set_mem_pragma(dbapi_conn: Any, _record: Any) -> None:
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

        Base.metadata.create_all(engine)
        factory = sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
        return engine, factory, False

    if isinstance(target, Path) or (
        isinstance(target, str) and "://" not in target
    ):
        db_path = Path(target).resolve()
        db_path.parent.mkdir(parents=True, exist_ok=True)
        url = f"sqlite+pysqlite:///{db_path.as_posix()}"
        engine = create_engine(
            url,
            connect_args={"check_same_thread": False, "timeout": 15},
            future=True,
        )

        @event.listens_for(engine, "connect")
        def _set_sqlite_pragma(dbapi_conn: Any, _record: Any) -> None:
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

        Base.metadata.create_all(engine)
        factory = sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
        return engine, factory, False

    url = normalize_db_url(str(target))
    is_pg = url.startswith("postgresql")
    connect_args: Dict[str, Any] = {}
    if is_pg:
        # 彻底兼容 Supabase Supavisor (6543 事务模式) 与 Neon PgBouncer，禁用客户端预处理语句缓存冲突
        connect_args["prepare_threshold"] = None
        connect_args["connect_timeout"] = 10

    engine = create_engine(
        url,
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=10,
        pool_recycle=240,
        connect_args=connect_args,
        future=True,
    )
    if not is_pg:
        Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
    return engine, factory, is_pg

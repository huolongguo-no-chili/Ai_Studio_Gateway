"""Alembic 迁移运行环境（自动读取 DATABASE_DIRECT_URL 或 DATABASE_URL）。"""

from __future__ import annotations

from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool

from app.config import normalize_db_url, settings
from app.db.models import Base

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def get_migration_url() -> str:
    raw = settings.database_direct_url or settings.database_url
    if not raw:
        fallback = settings.tmp_dir / "tasks.sqlite3"
        fallback.parent.mkdir(parents=True, exist_ok=True)
        return f"sqlite+pysqlite:///{fallback.as_posix()}"
    return normalize_db_url(raw)


def run_migrations_offline() -> None:
    url = get_migration_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    url = get_migration_url()
    connect_args = {"prepare_threshold": None} if url.startswith("postgresql") else {}
    connectable = create_engine(url, poolclass=pool.NullPool, connect_args=connect_args)

    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()

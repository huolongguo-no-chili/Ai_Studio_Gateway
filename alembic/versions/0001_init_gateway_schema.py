"""初始化 AI Studio Gateway 规范化三表 Schema（兼容 PostgreSQL 17 与本地测试 SQLite）。

Revision ID: 0001_init_gateway_schema
Revises:
Create Date: 2026-12-08
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op

from app.db.models import Base

revision: str = "0001_init_gateway_schema"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        Base.metadata.create_all(bind=bind, checkfirst=True)
        return

    op.execute(
        """
        create table if not exists public.gateway_nodes (
          boot_id text primary key,
          gpu_name text not null,
          vram_total_gb numeric(6,2) not null default 0,
          ram_total_gb numeric(6,2) not null default 0,
          public_origin text,
          app_version text not null,
          git_commit text,
          status text not null default 'online'
            check (status in ('online', 'offline')),
          started_at timestamptz not null default now(),
          last_heartbeat_at timestamptz not null default now()
        );
        """
    )
    op.execute(
        """
        create index if not exists gateway_nodes_status_heartbeat_idx
          on public.gateway_nodes (status, last_heartbeat_at desc);
        """
    )
    op.execute(
        """
        create table if not exists public.inference_tasks (
          task_id text primary key,
          node_boot_id text references public.gateway_nodes(boot_id) on delete set null,
          model_id text not null check (model_id in (
            'minimax_h3', 'flux3_klein', 'hy_mt3', 'qwen3_asr', 'qwen3_aligner', 'bs_roformer'
          )),
          mode text not null check (mode in ('sync', 'async')),
          endpoint text not null,
          status text not null check (status in (
            'queued', 'running', 'succeeded', 'failed', 'cancelled'
          )),
          phase text not null default 'queued',
          idempotency_key text,
          request_fingerprint text,
          params_summary jsonb not null default '{}'::jsonb,
          request_details jsonb not null default '{}'::jsonb
            check (pg_column_size(request_details) <= 65536),
          result_payload jsonb
            check (result_payload is null or pg_column_size(result_payload) <= 262144),
          has_ephemeral_media boolean not null default false,
          media_files jsonb not null default '[]'::jsonb,
          vram_snapshot jsonb not null default '{}'::jsonb,
          error_code text,
          error_message text,
          error_details jsonb,
          created_at timestamptz not null default now(),
          started_at timestamptz,
          cancel_requested_at timestamptz,
          finished_at timestamptz,
          elapsed_sec numeric(10,2)
        );
        """
    )
    op.execute(
        "create index if not exists inference_tasks_node_boot_id_idx on public.inference_tasks (node_boot_id);"
    )
    op.execute(
        "create index if not exists inference_tasks_created_task_idx on public.inference_tasks (created_at desc, task_id desc);"
    )
    op.execute(
        "create index if not exists inference_tasks_model_created_idx on public.inference_tasks (model_id, created_at desc, task_id desc);"
    )
    op.execute(
        "create index if not exists inference_tasks_status_created_idx on public.inference_tasks (status, created_at desc, task_id desc);"
    )
    op.execute(
        """
        create index if not exists inference_tasks_active_idx
          on public.inference_tasks (created_at asc)
          where status in ('queued', 'running');
        """
    )
    op.execute(
        """
        create unique index if not exists inference_tasks_idempotency_uidx
          on public.inference_tasks (idempotency_key)
          where idempotency_key is not null;
        """
    )
    op.execute(
        """
        create table if not exists public.task_timeline_events (
          id bigint generated always as identity primary key,
          task_id text not null references public.inference_tasks(task_id) on delete cascade,
          seq integer not null,
          stage text not null,
          status text not null check (status in ('info', 'ok', 'warn', 'err')),
          message text not null,
          elapsed_sec numeric(10,2) not null default 0,
          created_at timestamptz not null default now(),
          unique (task_id, seq)
        );
        """
    )


def downgrade() -> None:
    op.execute("drop table if exists public.task_timeline_events cascade;")
    op.execute("drop table if exists public.inference_tasks cascade;")
    op.execute("drop table if exists public.gateway_nodes cascade;")

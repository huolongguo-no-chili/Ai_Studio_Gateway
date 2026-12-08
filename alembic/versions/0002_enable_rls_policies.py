"""为全新 PostgreSQL 实例开启全部表（含 alembic_version）行级安全 (RLS)、最小权限回收与策略声明。

Revision ID: 0002_enable_rls_policies
Revises: 0001_init_gateway_schema
Create Date: 2026-12-08
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0002_enable_rls_policies"
down_revision: Union[str, None] = "0001_init_gateway_schema"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    op.execute(
        """
        do $$
        declare
          tbl text;
          r text;
          pol_name text;
          target_role text;
          is_owner boolean;
          rls_on boolean;
        begin
          target_role := case
            when exists (select 1 from pg_roles where rolname = 'gateway_app') then 'gateway_app'
            else current_user
          end;

          foreach tbl in array array['gateway_nodes', 'inference_tasks', 'task_timeline_events', 'alembic_version'] loop
            if not exists (
              select 1 from pg_class c
              join pg_namespace n on n.oid = c.relnamespace
              where n.nspname = 'public' and c.relname = tbl and c.relkind = 'r'
            ) then
              continue;
            end if;

            select c.relrowsecurity,
                   (pg_catalog.pg_get_userbyid(c.relowner) = current_user or exists (
                     select 1 from pg_roles where rolname = current_user and rolsuper
                   ))
              into rls_on, is_owner
              from pg_class c
              join pg_namespace n on n.oid = c.relnamespace
             where n.nspname = 'public' and c.relname = tbl;

            if not rls_on or is_owner then
              execute format('alter table public.%I enable row level security', tbl);
              execute format('revoke all on table public.%I from public', tbl);

              foreach r in array array['anon', 'authenticated'] loop
                if exists (select 1 from pg_roles where rolname = r) then
                  execute format('revoke all on table public.%I from %I', tbl, r);
                end if;
              end loop;

              pol_name := tbl || '_' || target_role || '_all';
              if not exists (
                select 1 from pg_policies
                where schemaname = 'public' and tablename = tbl and policyname = pol_name
              ) then
                execute format(
                  'create policy %I on public.%I for all to %I using (true) with check (true)',
                  pol_name, tbl, target_role
                );
              end if;
            end if;
          end loop;
        end
        $$;
        """
    )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    for tbl in ("alembic_version", "task_timeline_events", "inference_tasks", "gateway_nodes"):
        op.execute(f"alter table if exists public.{tbl} disable row level security;")

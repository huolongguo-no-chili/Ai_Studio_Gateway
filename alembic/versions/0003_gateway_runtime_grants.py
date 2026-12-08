"""Grant the runtime role the data privileges needed by the repository."""

from alembic import op

revision = "0003_gateway_runtime_grants"
down_revision = "0002_enable_rls_policies"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute("""
        do $$
        declare
          entry record;
          privilege text;
          seq_name regclass;
        begin
          if not exists (select from pg_roles where rolname = 'gateway_app') then return; end if;
          if not has_schema_privilege('gateway_app', 'public', 'usage') then
            grant usage on schema public to gateway_app;
          end if;
          for entry in select * from (values
            ('gateway_nodes', array['select', 'insert', 'update']),
            ('inference_tasks', array['select', 'insert', 'update', 'delete']),
            ('task_timeline_events', array['select', 'insert', 'delete'])
          ) as required(tbl, privileges) loop
            foreach privilege in array entry.privileges loop
              if not has_table_privilege('gateway_app', 'public.' || entry.tbl, privilege) then
                execute format('grant %s on public.%I to gateway_app', privilege, entry.tbl);
              end if;
            end loop;
          end loop;
          seq_name := pg_get_serial_sequence('public.task_timeline_events', 'id')::regclass;
          if seq_name is not null and not has_sequence_privilege('gateway_app', seq_name, 'usage') then
            execute format('grant usage on sequence %s to gateway_app', seq_name);
          end if;
        end $$;
    """)


def downgrade() -> None:
    # Existing installations may have granted these rights before Alembic.
    pass

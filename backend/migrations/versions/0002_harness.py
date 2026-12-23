"""Tasks with their queue, events, messages, trace and stored content."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0002"
down_revision = "0001"

_TIME = sa.DateTime(timezone=True)


def _task_id(table: str) -> tuple[sa.Column[object], sa.ForeignKeyConstraint]:
    return (
        sa.Column("task_id", sa.Uuid, nullable=False),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], name=f"fk_{table}_task_id", ondelete="CASCADE"),
    )


def upgrade() -> None:
    op.create_table(
        "tasks",
        sa.Column("id", sa.Uuid, server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("owner_id", sa.Uuid, nullable=False),
        sa.Column("request", JSONB, nullable=False),
        sa.Column("status", sa.String(20), server_default="queued", nullable=False),
        sa.Column("version", sa.Integer, server_default="0", nullable=False),
        sa.Column("runnable", sa.Boolean, server_default=sa.text("true"), nullable=False),
        sa.Column("cancel_requested", sa.Boolean, server_default=sa.text("false"), nullable=False),
        sa.Column("attempts", sa.Integer, server_default="0", nullable=False),
        sa.Column("worker_id", sa.String(64)),
        sa.Column("lease_until", _TIME),
        sa.Column("created_at", _TIME, server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_tasks"),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"], name="fk_tasks_owner_id", ondelete="CASCADE"),
    )
    op.create_index("ix_tasks_owner_id", "tasks", ["owner_id"])
    op.create_index("ix_tasks_waiting", "tasks", ["created_at"], postgresql_where=sa.text("runnable"))
    op.create_table(
        "task_events",
        *_task_id("task_events"),
        sa.Column("seq", sa.Integer, nullable=False, autoincrement=False),
        sa.Column("actor", sa.String(32), nullable=False),
        sa.Column("at", _TIME, nullable=False),
        sa.Column("event", JSONB, nullable=False),
        sa.PrimaryKeyConstraint("task_id", "seq", name="pk_task_events"),
    )
    op.create_table(
        "agent_messages",
        sa.Column("id", sa.Uuid, nullable=False),
        *_task_id("agent_messages"),
        sa.Column("sent_at", _TIME, nullable=False),
        sa.Column("message", JSONB, nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_agent_messages"),
    )
    op.create_index("ix_agent_messages_task_id", "agent_messages", ["task_id"])
    op.create_table(
        "trace_spans",
        sa.Column("id", sa.Uuid, nullable=False),
        *_task_id("trace_spans"),
        sa.Column("parent_id", sa.Uuid),
        sa.Column("agent", sa.String(32)),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("started_at", _TIME, nullable=False),
        sa.Column("ended_at", _TIME),
        sa.Column("attempt", sa.Integer, nullable=False),
        sa.Column("failure", sa.String(32)),
        sa.Column("usage", JSONB, nullable=False),
        sa.Column("input_ref", sa.String(64)),
        sa.Column("output_ref", sa.String(64)),
        sa.PrimaryKeyConstraint("id", name="pk_trace_spans"),
    )
    op.create_index("ix_trace_spans_task_id", "trace_spans", ["task_id"])
    op.create_table(
        "contents",
        *_task_id("contents"),
        sa.Column("ref", sa.String(64), nullable=False),
        sa.Column("sealed", sa.LargeBinary, nullable=False),
        sa.PrimaryKeyConstraint("task_id", "ref", name="pk_contents"),
    )


def downgrade() -> None:
    for table in ("contents", "trace_spans", "agent_messages", "task_events", "tasks"):
        op.drop_table(table)

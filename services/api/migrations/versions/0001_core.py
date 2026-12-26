"""core: jobs, idempotency records and activity events

Revision ID: 0001_core
Revises:
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001_core"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "activity_events",
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("actor_type", sa.String(), nullable=False),
        sa.Column("actor_name", sa.String(), nullable=False),
        sa.Column("action", sa.String(), nullable=False),
        sa.Column("target_type", sa.String(), nullable=False),
        sa.Column("target_id", sa.Uuid(), nullable=True),
        sa.Column("target_label", sa.String(), nullable=True),
        sa.Column("outcome", sa.String(), nullable=False),
        sa.Column("sentence", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("detail", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("changes", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("source", sa.String(), nullable=True),
        sa.Column("ai", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("correlation_id", sa.String(), nullable=True),
        sa.Column("corrects_event_id", sa.Uuid(), nullable=True),
        sa.Column("dedupe_key", sa.String(), nullable=True),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("facts", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("items", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("sample", sa.Boolean(), nullable=False),
        sa.Column("undo_possible", sa.Boolean(), nullable=False),
        sa.Column("undo_reason", sa.String(), nullable=True),
        sa.Column("undo_depends_on", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("ends_undo", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("undoes_event_id", sa.Uuid(), nullable=True),
        sa.Column("undo_root_id", sa.Uuid(), nullable=True),
        sa.Column("undo_number", sa.Integer(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_activity_events")),
        sa.UniqueConstraint("dedupe_key", name=op.f("uq_activity_events_dedupe_key")),
        sa.UniqueConstraint(
            "undo_root_id",
            "undo_number",
            name=op.f("uq_activity_events_undo_root_id_undo_number"),
        ),
    )
    op.create_index(
        "ix_activity_events_corrects_event_id",
        "activity_events",
        ["corrects_event_id"],
        unique=False,
    )
    op.create_index(
        "ix_activity_events_ends_undo",
        "activity_events",
        ["ends_undo"],
        unique=False,
        postgresql_using="gin",
    )
    op.create_index(
        "ix_activity_events_items",
        "activity_events",
        ["items"],
        unique=False,
        postgresql_using="gin",
        postgresql_ops={"items": "jsonb_path_ops"},
    )
    op.create_index(
        "ix_activity_events_correlation_id", "activity_events", ["correlation_id"], unique=False
    )
    op.create_index(
        "ix_activity_events_occurred_at", "activity_events", ["occurred_at", "id"], unique=False
    )
    op.create_index(
        "ix_activity_events_recorded_at", "activity_events", ["recorded_at"], unique=False
    )
    op.create_index(
        "ix_activity_events_target",
        "activity_events",
        ["target_type", "target_id", "occurred_at"],
        unique=False,
    )
    op.create_table(
        "idempotency_records",
        sa.Column("scope", sa.String(), nullable=False),
        sa.Column("key", sa.String(), nullable=False),
        sa.Column("fingerprint", sa.String(), nullable=False),
        sa.Column("result", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("scope", "key", name=op.f("pk_idempotency_records")),
    )
    op.create_index(
        op.f("ix_idempotency_records_key"), "idempotency_records", ["key"], unique=False
    )
    op.create_table(
        "unsaved_requests",
        sa.Column("key", sa.String(), nullable=False),
        sa.Column("problem", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("key", name=op.f("pk_unsaved_requests")),
    )
    op.create_table(
        "jobs",
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("dedupe_key", sa.String(), nullable=True),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column("lost_runs", sa.Integer(), nullable=False),
        sa.Column("run_after", sa.DateTime(timezone=True), nullable=False),
        sa.Column("lease_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("lease_token", sa.Uuid(), nullable=True),
        sa.Column("worker", sa.String(), nullable=True),
        sa.Column("cancel_requested", sa.Boolean(), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("correlation_id", sa.String(), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_jobs")),
    )
    op.create_index("ix_jobs_claim", "jobs", ["status", "run_after"], unique=False)
    op.create_index(
        "uq_jobs_waiting_dedupe_key",
        "jobs",
        ["dedupe_key"],
        unique=True,
        postgresql_where=sa.text("status = 'queued'"),
    )


def downgrade() -> None:
    op.drop_table("jobs")
    op.drop_table("unsaved_requests")
    op.drop_table("idempotency_records")
    op.drop_table("activity_events")

"""Store queue wishes independently of plates and schedules."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0016_quick_queue"
down_revision = "0015_quick_prints"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "planner_queue",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("model_id", sa.Uuid(), nullable=False),
        sa.Column("part_id", sa.Uuid()),
        sa.Column("revision_id", sa.Uuid()),
        sa.Column("plate_id", sa.Uuid()),
        sa.Column("dismissed_retries", postgresql.JSONB()),
        sa.Column("plate_ids", postgresql.JSONB()),
        sa.Column("sets", sa.BigInteger(), nullable=False),
        sa.Column("promoted_at", sa.DateTime(timezone=True)),
        sa.Column("skipped", sa.Boolean(), nullable=False),
        sa.Column("removed", sa.Boolean(), nullable=False),
        sa.Column("revisions", postgresql.JSONB(), nullable=False),
        sa.Column("missing", postgresql.JSONB(), nullable=False),
        sa.Column("reason", sa.String()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.CheckConstraint("sets >= 1", name="positive_sets"),
    )
    op.create_index("ix_planner_queue_model_id", "planner_queue", ["model_id"])


def downgrade() -> None:
    op.drop_table("planner_queue")

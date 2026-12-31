"""demo: whether the demo data is loaded

Revision ID: 0010_demo
Revises: 0009_ai
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0010_demo"
down_revision = "0009_ai"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "demo_state",
        sa.Column("id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("state", sa.String(), nullable=False),
        sa.Column("models_done", sa.Integer(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=True),
        sa.Column("problem", sa.Text(), nullable=True),
        sa.Column("loaded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("differences", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("made", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.CheckConstraint("id = 1", name=op.f("ck_demo_state_only_one")),
        sa.CheckConstraint(
            "state IN ('none', 'loading', 'loaded')", name=op.f("ck_demo_state_state_known")
        ),
        sa.CheckConstraint(
            "(state = 'loaded') = (loaded_at IS NOT NULL)",
            name=op.f("ck_demo_state_loaded_has_a_time"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_demo_state")),
    )


def downgrade() -> None:
    op.drop_table("demo_state")

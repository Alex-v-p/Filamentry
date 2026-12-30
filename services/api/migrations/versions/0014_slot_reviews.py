"""Save late slot reviews independently of their ledger answers.

Revision ID: 0014_slot_reviews
Revises: 0013_trial_uploads
"""

import sqlalchemy as sa
from alembic import op

revision = "0014_slot_reviews"
down_revision = "0013_trial_uploads"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "filament_slot_reviews",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("slot_event_id", sa.Uuid(), nullable=False),
        sa.Column("printer_id", sa.Uuid(), nullable=False),
        sa.Column("attempt_id", sa.Uuid(), nullable=False),
        sa.Column("settlement_number", sa.Integer(), nullable=False),
        sa.Column("from_spool_id", sa.Uuid(), nullable=False),
        sa.Column("to_spool_id", sa.Uuid(), nullable=False),
        sa.Column("channel", sa.Integer(), nullable=True),
        sa.Column("grams", sa.Numeric(12, 3), nullable=True),
        sa.Column("keep_event_id", sa.Uuid(), nullable=True),
        sa.Column("move_event_id", sa.Uuid(), nullable=True),
    )
    op.create_index("ix_filament_slot_reviews_printer_id", "filament_slot_reviews", ["printer_id"])
    op.create_index("ix_filament_slot_reviews_attempt_id", "filament_slot_reviews", ["attempt_id"])


def downgrade() -> None:
    op.drop_table("filament_slot_reviews")

"""ai: which pictures of a camera trial were chosen together

A migration of its own, because ``0009_ai`` was pushed already: a database that has it would never
get the column. ``IF NOT EXISTS`` is for development databases that were made while the column still
stood in ``0009_ai``.

Revision ID: 0013_trial_uploads
Revises: 0012_own_slots
"""

from alembic import op

revision = "0013_trial_uploads"
down_revision = "0012_own_slots"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE ai_trial_pictures ADD COLUMN IF NOT EXISTS upload_id UUID")


def downgrade() -> None:
    op.execute("ALTER TABLE ai_trial_pictures DROP COLUMN IF EXISTS upload_id")

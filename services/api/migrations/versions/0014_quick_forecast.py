"""Remember the estimate at a failed fit check without an accepted schedule."""

import sqlalchemy as sa
from alembic import op

revision = "0014_quick_forecast"
down_revision = "0013_trial_uploads"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("planner_fit_answers", sa.Column("failed_estimate_id", sa.Uuid(), nullable=True))


def downgrade() -> None:
    op.drop_column("planner_fit_answers", "failed_estimate_id")

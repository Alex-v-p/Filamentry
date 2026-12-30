"""Keep a model-only log and the owner's decision to print outside the queue."""

from alembic import op

revision = "0014_quick_prints"
down_revision = "0013_trial_uploads"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE printer_attempts ADD COLUMN logged_model_id UUID")
    op.execute(
        "ALTER TABLE printer_attempts ADD COLUMN outside_plan BOOLEAN NOT NULL DEFAULT false"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE printer_attempts DROP COLUMN outside_plan")
    op.execute("ALTER TABLE printer_attempts DROP COLUMN logged_model_id")

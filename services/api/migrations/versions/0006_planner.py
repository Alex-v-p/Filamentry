"""planner (owner: B7)

Reserved for its module during the first build, so parallel work keeps one Alembic head. The owning
slice fills it in. Once released it is frozen like any other revision.

Revision ID: 0006_planner
Revises: 0005_spools
"""

revision = "0006_planner"
down_revision = "0005_spools"
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass

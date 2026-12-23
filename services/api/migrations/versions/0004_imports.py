"""imports (owner: B4)

Reserved for its module during the first build, so parallel work keeps one Alembic head. The owning
slice fills it in. Once released it is frozen like any other revision.

Revision ID: 0004_imports
Revises: 0003_library
"""

revision = "0004_imports"
down_revision = "0003_library"
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass

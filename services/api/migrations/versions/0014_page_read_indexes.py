"""Indexes for the model page and its print history.

Revision ID: 0014_page_read_indexes
Revises: 0013_trial_uploads
"""

from alembic import op

revision = "0014_page_read_indexes"
down_revision = "0013_trial_uploads"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index("ix_library_revisions_part_id", "library_revisions", ["part_id"])
    op.create_index(
        "ix_printer_attempt_contents_revision_id", "printer_attempt_contents", ["revision_id"]
    )
    op.create_index("ix_printer_attempts_plate_id", "printer_attempts", ["plate_id"])


def downgrade() -> None:
    op.drop_index("ix_printer_attempts_plate_id", table_name="printer_attempts")
    op.drop_index("ix_printer_attempt_contents_revision_id", table_name="printer_attempt_contents")
    op.drop_index("ix_library_revisions_part_id", table_name="library_revisions")

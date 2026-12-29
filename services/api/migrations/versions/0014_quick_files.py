"""Durable intake receipts and automatic original filing."""

from alembic import op

revision = "0014_quick_files"
down_revision = "0013_trial_uploads"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE imports_drops (
            id uuid PRIMARY KEY,
            expected_count integer,
            finished boolean NOT NULL DEFAULT false,
            undone boolean NOT NULL DEFAULT false
        )
    """)
    op.execute("""
        CREATE TABLE imports_drop_items (
            drop_id uuid NOT NULL REFERENCES imports_drops(id),
            item_id uuid NOT NULL,
            request_key varchar NOT NULL,
            receipt jsonb NOT NULL,
            file_name varchar NOT NULL,
            relative_path varchar,
            PRIMARY KEY (drop_id, item_id)
        )
    """)
    op.execute("""
        ALTER TABLE imports_records ADD COLUMN automatic boolean NOT NULL DEFAULT false
    """)
    op.execute(
        "ALTER TABLE imports_folders ADD COLUMN automatic boolean NOT NULL DEFAULT false"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE imports_folders DROP COLUMN automatic")
    op.execute("ALTER TABLE imports_records DROP COLUMN automatic")
    op.execute("DROP TABLE imports_drop_items")
    op.execute("DROP TABLE imports_drops")

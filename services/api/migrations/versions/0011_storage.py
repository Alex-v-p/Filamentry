"""storage: sizes, signs of life of the worker, restores and the mark of this data

Revision ID: 0011_storage
Revises: 0010_demo
"""

import sqlalchemy as sa
from alembic import op

revision = "0011_storage"
down_revision = "0010_demo"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "storage_usage",
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("measured_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("kind", name=op.f("pk_storage_usage")),
    )
    op.create_table(
        "storage_worker_parts",
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("last_sign_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("max_silence_s", sa.Float(), nullable=False),
        sa.Column("reported_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("name", name=op.f("pk_storage_worker_parts")),
    )
    op.create_table(
        "storage_watch",
        sa.Column("id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("files_lost_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ai_lost_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_storage_watch")),
    )
    op.create_table(
        "storage_restores",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("backup_name", sa.String(), nullable=False),
        sa.Column("backup_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("outcome", sa.String(), nullable=False),
        sa.Column("problem", sa.String(), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_storage_restores")),
    )
    op.create_table(
        "storage_data_mark",
        sa.Column("id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("mark", sa.Uuid(), nullable=False),
        sa.CheckConstraint("id = 1", name=op.f("ck_storage_data_mark_single_row")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_storage_data_mark")),
    )
    # Here, because a migration runs once per set of data, however many processes start.
    op.execute("INSERT INTO storage_data_mark (id, mark) VALUES (1, gen_random_uuid())")


def downgrade() -> None:
    op.drop_table("storage_data_mark")
    op.drop_table("storage_restores")
    op.drop_table("storage_watch")
    op.drop_table("storage_worker_parts")
    op.drop_table("storage_usage")

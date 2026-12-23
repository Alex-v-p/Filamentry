"""library (owner: B3)

Reserved for its module during the first build, so parallel work keeps one Alembic head. The owning
slice fills it in. Once released it is frozen like any other revision.

Revision ID: 0003_library
Revises: 0002_auth
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0003_library"
down_revision = "0002_auth"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "library_models",
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("creator", sa.String(), nullable=True),
        sa.Column("origin", sa.String(), nullable=True),
        sa.Column("source_url", sa.Text(), nullable=True),
        sa.Column("licence", sa.String(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_library_models")),
    )
    op.create_table(
        "library_stored_files",
        sa.Column("sha256", sa.String(), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_library_stored_files")),
        sa.UniqueConstraint("sha256", name=op.f("uq_library_stored_files_sha256")),
    )
    op.create_table(
        "library_derivatives",
        sa.Column("stored_file_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("path", sa.String(), nullable=False),
        sa.Column("media_type", sa.String(), nullable=False),
        sa.Column("details", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["stored_file_id"],
            ["library_stored_files.id"],
            name=op.f("fk_library_derivatives_stored_file_id"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_library_derivatives")),
        sa.UniqueConstraint(
            "stored_file_id", "kind", name=op.f("uq_library_derivatives_stored_file_id_kind")
        ),
    )
    op.create_table(
        "library_parts",
        sa.Column("model_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(), nullable=True),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("optional", sa.Boolean(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.CheckConstraint("quantity > 0", name=op.f("ck_library_parts_quantity_positive")),
        sa.ForeignKeyConstraint(
            ["model_id"], ["library_models.id"], name=op.f("fk_library_parts_model_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_library_parts")),
        sa.UniqueConstraint(
            "model_id",
            "name",
            name=op.f("uq_library_parts_model_id_name"),
            postgresql_nulls_not_distinct=True,
        ),
    )
    op.create_table(
        "library_revisions",
        sa.Column("part_id", sa.Uuid(), nullable=False),
        sa.Column("label", sa.String(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("fit", sa.String(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["part_id"], ["library_parts.id"], name=op.f("fk_library_revisions_part_id")
        ),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_library_revisions")),
        sa.UniqueConstraint("part_id", "label", name=op.f("uq_library_revisions_part_id_label")),
    )
    op.create_table(
        "library_model_files",
        sa.Column("model_id", sa.Uuid(), nullable=False),
        sa.Column("revision_id", sa.Uuid(), nullable=True),
        sa.Column("stored_file_id", sa.Uuid(), nullable=False),
        sa.Column("display_name", sa.String(), nullable=False),
        sa.Column("role", sa.String(), nullable=False),
        sa.Column("watched_path", sa.Text(), nullable=True),
        sa.Column("missing_since", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["model_id"], ["library_models.id"], name=op.f("fk_library_model_files_model_id")
        ),
        sa.ForeignKeyConstraint(
            ["revision_id"],
            ["library_revisions.id"],
            name=op.f("fk_library_model_files_revision_id"),
        ),
        sa.ForeignKeyConstraint(
            ["stored_file_id"],
            ["library_stored_files.id"],
            name=op.f("fk_library_model_files_stored_file_id"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_library_model_files")),
    )
    op.create_index(
        op.f("ix_library_model_files_model_id"), "library_model_files", ["model_id"], unique=False
    )
    op.create_index(
        op.f("ix_library_model_files_revision_id"),
        "library_model_files",
        ["revision_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_library_model_files_stored_file_id"),
        "library_model_files",
        ["stored_file_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_table("library_model_files")
    op.drop_table("library_revisions")
    op.drop_table("library_parts")
    op.drop_table("library_derivatives")
    op.drop_table("library_stored_files")
    op.drop_table("library_models")

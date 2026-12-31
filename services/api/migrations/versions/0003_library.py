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
    # Typo-tolerant search compares words by their trigrams.
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    # Names in Dutch order: capitals don't count and numbers go by their value.
    op.execute("CREATE COLLATION library_names (provider = icu, locale = 'nl-u-kn-true-ks-level2')")
    op.create_table(
        "library_models",
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("creator", sa.String(), nullable=True),
        sa.Column("origin", sa.String(), nullable=True),
        sa.Column("licence", sa.String(), nullable=True),
        sa.Column("attribution", sa.Text(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("favourited_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_opened_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_demo", sa.Boolean(), nullable=False),
        sa.Column("entered_size_x", sa.Numeric(precision=14, scale=4), nullable=True),
        sa.Column("entered_size_y", sa.Numeric(precision=14, scale=4), nullable=True),
        sa.Column("entered_size_z", sa.Numeric(precision=14, scale=4), nullable=True),
        sa.Column("entered_size_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("own_tags_only", sa.Boolean(), nullable=False),
        sa.Column("description_proposal_id", sa.Uuid(), nullable=True),
        sa.Column("description_accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_library_models")),
    )
    op.create_table(
        "library_model_filaments",
        sa.Column("model_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("material", sa.String(), nullable=True),
        sa.Column("colour_name", sa.String(), nullable=True),
        sa.Column("colour_hex", sa.String(), nullable=True),
        sa.ForeignKeyConstraint(
            ["model_id"], ["library_models.id"], name=op.f("fk_library_model_filaments_model_id")
        ),
        sa.PrimaryKeyConstraint("model_id", "position", name=op.f("pk_library_model_filaments")),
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
        "library_file_holds",
        sa.Column("holder_type", sa.String(), nullable=False),
        sa.Column("holder_id", sa.Uuid(), nullable=False),
        sa.Column("stored_file_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["stored_file_id"],
            ["library_stored_files.id"],
            name=op.f("fk_library_file_holds_stored_file_id"),
        ),
        sa.PrimaryKeyConstraint("holder_type", "holder_id", name=op.f("pk_library_file_holds")),
    )
    op.create_index(
        op.f("ix_library_file_holds_stored_file_id"), "library_file_holds", ["stored_file_id"]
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
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("merged_into_id", sa.Uuid(), nullable=True),
        sa.Column("filaments", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("shares_colour", sa.Boolean(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["merged_into_id"],
            ["library_parts.id"],
            name=op.f("fk_library_parts_merged_into_id"),
        ),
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
        sa.Column("preferred_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("kept_by_app", sa.Boolean(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("merged_into_id", sa.Uuid(), nullable=True),
        sa.Column("unit_choice", sa.String(), nullable=True),
        sa.Column("unit_set_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("entered_size_x", sa.Numeric(precision=14, scale=4), nullable=True),
        sa.Column("entered_size_y", sa.Numeric(precision=14, scale=4), nullable=True),
        sa.Column("entered_size_z", sa.Numeric(precision=14, scale=4), nullable=True),
        sa.Column("entered_size_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["part_id"], ["library_parts.id"], name=op.f("fk_library_revisions_part_id")
        ),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["merged_into_id"],
            ["library_revisions.id"],
            name=op.f("fk_library_revisions_merged_into_id"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_library_revisions")),
    )
    op.create_index(
        "uq_library_revisions_label",
        "library_revisions",
        ["part_id", sa.text("lower(label)")],
        unique=True,
        postgresql_where=sa.text("archived_at IS NULL"),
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
        sa.Column("is_cover", sa.Boolean(), nullable=False),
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
    op.create_index(
        "uq_library_model_files_cover",
        "library_model_files",
        ["model_id"],
        unique=True,
        postgresql_where=sa.text("is_cover"),
    )
    op.create_index(
        "uq_library_revisions_preferred",
        "library_revisions",
        ["part_id"],
        unique=True,
        postgresql_where=sa.text("preferred_at IS NOT NULL"),
    )
    op.create_table(
        "library_fit_records",
        sa.Column("revision_id", sa.Uuid(), nullable=False),
        sa.Column("verdict", sa.String(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("noted_on", sa.Date(), nullable=False),
        sa.Column("attempt_id", sa.Uuid(), nullable=True),
        sa.Column("reasons", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("other_reason", sa.Text(), nullable=True),
        sa.Column("replaced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["revision_id"],
            ["library_revisions.id"],
            name=op.f("fk_library_fit_records_revision_id"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_library_fit_records")),
    )
    op.create_index(
        op.f("ix_library_fit_records_revision_id"), "library_fit_records", ["revision_id"]
    )
    op.create_table(
        "library_prints",
        sa.Column("attempt_id", sa.Uuid(), nullable=True),
        sa.Column("model_id", sa.Uuid(), nullable=False),
        sa.Column("revision_id", sa.Uuid(), nullable=True),
        sa.Column("outcome", sa.String(), nullable=False),
        sa.Column("copies", sa.Integer(), nullable=True),
        sa.Column("copies_good", sa.Integer(), nullable=True),
        sa.Column("copies_failed", sa.Integer(), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("printer_name", sa.String(), nullable=True),
        sa.Column("material", sa.String(), nullable=True),
        sa.Column("colour_name", sa.String(), nullable=True),
        sa.Column("grams", sa.Numeric(precision=12, scale=3), nullable=True),
        sa.Column("grams_provenance", sa.String(), nullable=True),
        sa.Column("plate_grams", sa.Numeric(precision=12, scale=3), nullable=True),
        sa.Column("duration_s", sa.Integer(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("simulated", sa.Boolean(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["model_id"], ["library_models.id"], name=op.f("fk_library_prints_model_id")
        ),
        sa.ForeignKeyConstraint(
            ["revision_id"], ["library_revisions.id"], name=op.f("fk_library_prints_revision_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_library_prints")),
        sa.UniqueConstraint(
            "attempt_id", "revision_id", name=op.f("uq_library_prints_attempt_id_revision_id")
        ),
    )
    op.create_index(op.f("ix_library_prints_model_id"), "library_prints", ["model_id"])
    op.create_index(op.f("ix_library_prints_revision_id"), "library_prints", ["revision_id"])
    op.create_index(
        "uq_library_prints_unknown_contents",
        "library_prints",
        ["attempt_id", "model_id"],
        unique=True,
        postgresql_where=sa.text("revision_id IS NULL"),
    )
    op.create_table(
        "library_file_facts",
        sa.Column("stored_file_id", sa.Uuid(), nullable=False),
        sa.Column("size_x", sa.Numeric(precision=14, scale=4), nullable=True),
        sa.Column("size_y", sa.Numeric(precision=14, scale=4), nullable=True),
        sa.Column("size_z", sa.Numeric(precision=14, scale=4), nullable=True),
        sa.Column("unit", sa.String(), nullable=True),
        sa.Column("unit_provenance", sa.String(), nullable=True),
        sa.Column("triangle_count", sa.Integer(), nullable=True),
        sa.Column("component_count", sa.Integer(), nullable=True),
        sa.Column("is_closed", sa.Boolean(), nullable=True),
        sa.Column("plate_sizes", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("problem", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["stored_file_id"],
            ["library_stored_files.id"],
            name=op.f("fk_library_file_facts_stored_file_id"),
        ),
        sa.PrimaryKeyConstraint("stored_file_id", name=op.f("pk_library_file_facts")),
    )
    op.create_table(
        "library_tag_names",
        sa.Column("key", sa.String(), nullable=False),
        sa.Column("label", sa.String(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_library_tag_names")),
        sa.UniqueConstraint("key", name=op.f("uq_library_tag_names_key")),
    )
    op.create_table(
        "library_tags",
        sa.Column("model_id", sa.Uuid(), nullable=False),
        sa.Column("key", sa.String(), nullable=False),
        sa.Column("label", sa.String(), nullable=False),
        sa.Column("state", sa.String(), nullable=False),
        sa.Column("proposal_id", sa.Uuid(), nullable=True),
        sa.Column("origin", sa.String(), nullable=True),
        sa.Column("applied_by", sa.String(), nullable=True),
        sa.Column("owner_changed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["model_id"], ["library_models.id"], name=op.f("fk_library_tags_model_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_library_tags")),
        sa.UniqueConstraint("model_id", "key", name=op.f("uq_library_tags_model_id_key")),
    )
    op.create_table(
        "library_tag_proposals",
        sa.Column("proposal_id", sa.Uuid(), nullable=False),
        sa.Column("model_id", sa.Uuid(), nullable=False),
        sa.Column("key", sa.String(), nullable=False),
        sa.Column("origin", sa.String(), nullable=False),
        sa.Column("evidence", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("accepted", sa.Boolean(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["model_id"], ["library_models.id"], name=op.f("fk_library_tag_proposals_model_id")
        ),
        sa.PrimaryKeyConstraint("proposal_id", name=op.f("pk_library_tag_proposals")),
    )
    op.create_table(
        "library_aliases",
        sa.Column("model_id", sa.Uuid(), nullable=False),
        sa.Column("key", sa.String(), nullable=False),
        sa.Column("label", sa.String(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["model_id"], ["library_models.id"], name=op.f("fk_library_aliases_model_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_library_aliases")),
        sa.UniqueConstraint("model_id", "key", name=op.f("uq_library_aliases_model_id_key")),
    )
    op.create_table(
        "library_collections",
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("key", sa.String(), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_library_collections")),
        sa.UniqueConstraint("key", name=op.f("uq_library_collections_key")),
    )
    op.create_table(
        "library_collection_models",
        sa.Column("collection_id", sa.Uuid(), nullable=False),
        sa.Column("model_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["collection_id"],
            ["library_collections.id"],
            name=op.f("fk_library_collection_models_collection_id"),
        ),
        sa.ForeignKeyConstraint(
            ["model_id"],
            ["library_models.id"],
            name=op.f("fk_library_collection_models_model_id"),
        ),
        sa.PrimaryKeyConstraint(
            "collection_id", "model_id", name=op.f("pk_library_collection_models")
        ),
    )
    op.create_index(
        op.f("ix_library_collection_models_model_id"), "library_collection_models", ["model_id"]
    )
    op.create_table(
        "library_source_links",
        sa.Column("model_id", sa.Uuid(), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("url_key", sa.Text(), nullable=False),
        sa.Column("label", sa.String(), nullable=True),
        sa.Column("version_text", sa.String(), nullable=True),
        sa.Column("not_working_since", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["model_id"], ["library_models.id"], name=op.f("fk_library_source_links_model_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_library_source_links")),
        sa.UniqueConstraint(
            "model_id", "url_key", name=op.f("uq_library_source_links_model_id_url_key")
        ),
    )
    op.create_index(op.f("ix_library_source_links_url_key"), "library_source_links", ["url_key"])
    op.create_table(
        "library_related_models",
        sa.Column("first_id", sa.Uuid(), nullable=False),
        sa.Column("second_id", sa.Uuid(), nullable=False),
        sa.Column("answer", sa.String(), nullable=False),
        sa.Column("answered_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("first_id < second_id", name=op.f("ck_library_related_models_in_order")),
        sa.ForeignKeyConstraint(
            ["first_id"], ["library_models.id"], name=op.f("fk_library_related_models_first_id")
        ),
        sa.ForeignKeyConstraint(
            ["second_id"], ["library_models.id"], name=op.f("fk_library_related_models_second_id")
        ),
        sa.PrimaryKeyConstraint("first_id", "second_id", name=op.f("pk_library_related_models")),
    )
    op.create_index(
        op.f("ix_library_related_models_second_id"), "library_related_models", ["second_id"]
    )
    op.create_table(
        "library_removed_files",
        sa.Column("model_file_id", sa.Uuid(), nullable=False),
        sa.Column("model_id", sa.Uuid(), nullable=False),
        sa.Column("reference", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("removed_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["model_id"], ["library_models.id"], name=op.f("fk_library_removed_files_model_id")
        ),
        sa.PrimaryKeyConstraint("model_file_id", name=op.f("pk_library_removed_files")),
    )
    op.create_index(
        op.f("ix_library_removed_files_model_id"), "library_removed_files", ["model_id"]
    )
    op.create_table(
        "library_search_words",
        sa.Column("model_id", sa.Uuid(), nullable=False),
        sa.Column("field", sa.String(), nullable=False),
        sa.Column("value", sa.Text(), nullable=False),
        sa.Column("word", sa.String(), nullable=False),
        sa.Column("part_id", sa.Uuid(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["part_id"], ["library_parts.id"], name=op.f("fk_library_search_words_part_id")
        ),
        sa.ForeignKeyConstraint(
            ["model_id"], ["library_models.id"], name=op.f("fk_library_search_words_model_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_library_search_words")),
    )
    op.create_index(op.f("ix_library_search_words_model_id"), "library_search_words", ["model_id"])
    op.create_table(
        "library_saved_searches",
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("key", sa.String(), nullable=False),
        sa.Column("filters", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("names", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_library_saved_searches")),
        sa.UniqueConstraint("key", name=op.f("uq_library_saved_searches_key")),
    )
    op.create_table(
        "library_recent_searches",
        sa.Column("key", sa.String(), nullable=False),
        sa.Column("text", sa.String(), nullable=False),
        sa.Column("searched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("opened_model_id", sa.Uuid(), nullable=True),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["opened_model_id"],
            ["library_models.id"],
            name=op.f("fk_library_recent_searches_opened_model_id"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_library_recent_searches")),
        sa.UniqueConstraint("key", name=op.f("uq_library_recent_searches_key")),
    )
    op.create_table(
        "library_declined_names",
        sa.Column("model_id", sa.Uuid(), nullable=False),
        sa.Column("key", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["model_id"], ["library_models.id"], name=op.f("fk_library_declined_names_model_id")
        ),
        sa.PrimaryKeyConstraint("model_id", "key", name=op.f("pk_library_declined_names")),
    )
    op.create_table(
        "library_undo_rows",
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("model_id", sa.Uuid(), nullable=True),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("table", sa.String(), nullable=False),
        sa.Column("key", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("before", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("after", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["model_id"], ["library_models.id"], name=op.f("fk_library_undo_rows_model_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_library_undo_rows")),
    )
    op.create_index(op.f("ix_library_undo_rows_event_id"), "library_undo_rows", ["event_id"])
    op.create_index(op.f("ix_library_undo_rows_model_id"), "library_undo_rows", ["model_id"])


def downgrade() -> None:
    for table in (
        "library_undo_rows",
        "library_removed_files",
        "library_related_models",
        "library_declined_names",
        "library_recent_searches",
        "library_saved_searches",
        "library_search_words",
        "library_source_links",
        "library_collection_models",
        "library_collections",
        "library_aliases",
        "library_tag_proposals",
        "library_tags",
        "library_tag_names",
        "library_file_facts",
        "library_prints",
        "library_fit_records",
        "library_model_files",
        "library_revisions",
        "library_parts",
        "library_derivatives",
        "library_file_holds",
        "library_stored_files",
        "library_model_filaments",
        "library_models",
    ):
        op.drop_table(table)

    op.execute("DROP COLLATION library_names")

"""imports (owner: B4)

Reserved for its module during the first build, so parallel work keeps one Alembic head. The owning
slice fills it in. Once released it is frozen like any other revision.

Revision ID: 0004_imports
Revises: 0003_library
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0004_imports"
down_revision = "0003_library"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "imports_folders",
        sa.Column("path", sa.Text(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("interval", sa.String(), nullable=False),
        sa.Column("collection", sa.String(), nullable=True),
        sa.Column("is_paused", sa.Boolean(), nullable=False),
        sa.Column("skips", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("is_demo", sa.Boolean(), nullable=False),
        sa.Column("state", sa.String(), nullable=False),
        sa.Column("state_since", sa.DateTime(timezone=True), nullable=True),
        sa.Column("root_identity", sa.String(), nullable=True),
        sa.Column("other_identity", sa.String(), nullable=True),
        sa.Column("disk_question_id", sa.Uuid(), nullable=True),
        sa.Column("is_empty_confirmed", sa.Boolean(), nullable=False),
        sa.Column("loss_recorded", sa.Boolean(), nullable=False),
        sa.Column("lost_since", sa.DateTime(timezone=True), nullable=True),
        sa.Column("lost_reason", sa.String(), nullable=True),
        sa.Column("reason_since", sa.DateTime(timezone=True), nullable=True),
        sa.Column("alerted_reason", sa.String(), nullable=True),
        sa.Column("skipped_links", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("other_files", sa.Integer(), nullable=False),
        sa.Column("next_check_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_check_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_good_check_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("check_started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("files_checked", sa.Integer(), nullable=True),
        sa.Column("files_to_check", sa.Integer(), nullable=True),
        sa.Column("is_check_ending", sa.Boolean(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_imports_folders")),
        sa.UniqueConstraint("path", name=op.f("uq_imports_folders_path")),
    )
    op.create_index(
        op.f("ix_imports_folders_next_check_at"), "imports_folders", ["next_check_at"], unique=False
    )
    op.create_table(
        "imports_first_looks",
        sa.Column("folder_id", sa.Uuid(), nullable=False),
        sa.Column("state", sa.String(), nullable=False),
        sa.Column("files_read", sa.Integer(), nullable=False),
        sa.Column("files_total", sa.Integer(), nullable=True),
        sa.Column("groups", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("choices", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["folder_id"], ["imports_folders.id"], name=op.f("fk_imports_first_looks_folder_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_imports_first_looks")),
        sa.UniqueConstraint("folder_id", name=op.f("uq_imports_first_looks_folder_id")),
    )
    op.create_table(
        "imports_left_out",
        sa.Column("folder_id", sa.Uuid(), nullable=False),
        sa.Column("sha256", sa.String(), nullable=True),
        sa.Column("path", sa.Text(), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("mtime_ns", sa.BigInteger(), nullable=False),
        sa.Column("reason", sa.String(), nullable=False),
        sa.Column("is_gone", sa.Boolean(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["folder_id"], ["imports_folders.id"], name=op.f("fk_imports_left_out_folder_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_imports_left_out")),
    )
    op.create_index(
        op.f("ix_imports_left_out_folder_id"), "imports_left_out", ["folder_id"], unique=False
    )
    op.create_index(
        "uq_imports_left_out_content",
        "imports_left_out",
        ["folder_id", "sha256"],
        unique=True,
        postgresql_where=sa.text("sha256 IS NOT NULL"),
    )
    op.create_index(
        "uq_imports_left_out_place",
        "imports_left_out",
        ["folder_id", "path"],
        unique=True,
        postgresql_where=sa.text("sha256 IS NULL"),
    )
    op.create_table(
        "imports_turned_down",
        sa.Column("drop_id", sa.Uuid(), nullable=True),
        sa.Column("file_name", sa.String(), nullable=False),
        sa.Column("code", sa.String(), nullable=False),
        sa.Column("limit", sa.BigInteger(), nullable=True),
        sa.Column("measured", sa.BigInteger(), nullable=True),
        sa.Column("device", sa.String(), nullable=True),
        sa.Column("folder_id", sa.Uuid(), nullable=True),
        sa.Column("is_demo", sa.Boolean(), nullable=False),
        sa.Column("gone_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_imports_turned_down")),
    )
    op.create_index(
        op.f("ix_imports_turned_down_folder_id"), "imports_turned_down", ["folder_id"], unique=False
    )
    op.create_table(
        "imports_checker",
        sa.Column("id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("id = 1", name=op.f("ck_imports_checker_one_row")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_imports_checker")),
    )
    op.create_table(
        "imports_model_drafts",
        sa.Column("model_id", sa.Uuid(), nullable=False),
        sa.Column("purpose", sa.String(), nullable=False),
        sa.Column("revision_id", sa.Uuid(), nullable=True),
        sa.Column("plate_id", sa.Uuid(), nullable=True),
        sa.Column("for_filaments", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("draft", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("saved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_imports_model_drafts")),
    )
    op.create_index(
        op.f("ix_imports_model_drafts_model_id"), "imports_model_drafts", ["model_id"], unique=False
    )
    op.create_table(
        "imports_projects",
        sa.Column("model_id", sa.Uuid(), nullable=False),
        sa.Column("revision_id", sa.Uuid(), nullable=True),
        sa.Column("model_file_id", sa.Uuid(), nullable=False),
        sa.Column("stored_file_id", sa.Uuid(), nullable=False),
        sa.Column("display_name", sa.String(), nullable=False),
        sa.Column("fingerprint", sa.String(), nullable=True),
        sa.Column("printer_model", sa.String(), nullable=True),
        sa.Column("nozzle_mm", sa.Numeric(precision=12, scale=3), nullable=True),
        sa.Column("bed_type", sa.String(), nullable=True),
        sa.Column("layer_height_mm", sa.Numeric(precision=12, scale=3), nullable=True),
        sa.Column("authoring_tool", sa.String(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_imports_projects")),
        sa.UniqueConstraint("model_file_id", name=op.f("uq_imports_projects_model_file_id")),
    )
    op.create_index(
        op.f("ix_imports_projects_fingerprint"), "imports_projects", ["fingerprint"], unique=False
    )
    op.create_index(
        op.f("ix_imports_projects_model_id"), "imports_projects", ["model_id"], unique=False
    )
    op.create_table(
        "imports_watched_files",
        sa.Column("folder_id", sa.Uuid(), nullable=True),
        sa.Column("path", sa.Text(), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("mtime_ns", sa.BigInteger(), nullable=False),
        sa.Column("unchanged_since", sa.DateTime(timezone=True), nullable=False),
        sa.Column("state", sa.String(), nullable=False),
        sa.Column("sha256", sa.String(), nullable=True),
        sa.Column("stored_file_id", sa.Uuid(), nullable=True),
        sa.Column("model_id", sa.Uuid(), nullable=True),
        sa.Column("model_file_id", sa.Uuid(), nullable=True),
        sa.Column("group_key", sa.String(), nullable=True),
        sa.Column("group_name", sa.String(), nullable=True),
        sa.Column("added_model_id", sa.Uuid(), nullable=True),
        sa.Column("seen_sha256", sa.String(), nullable=True),
        sa.Column("is_untold", sa.Boolean(), nullable=False),
        sa.Column("is_gone", sa.Boolean(), nullable=False),
        sa.Column("is_displaced", sa.Boolean(), nullable=False),
        sa.Column("replaced_library_file", sa.Boolean(), nullable=False),
        sa.Column("absent_scans", sa.Integer(), nullable=False),
        sa.Column("missing_since", sa.DateTime(timezone=True), nullable=True),
        sa.Column("note", sa.String(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["folder_id"], ["imports_folders.id"], name=op.f("fk_imports_watched_files_folder_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_imports_watched_files")),
    )
    op.create_index(
        "uq_imports_watched_files_path",
        "imports_watched_files",
        ["folder_id", "path"],
        unique=True,
        postgresql_where=sa.text("NOT is_displaced"),
        postgresql_nulls_not_distinct=True,
    )
    op.create_index(
        op.f("ix_imports_watched_files_sha256"), "imports_watched_files", ["sha256"], unique=False
    )
    op.create_table(
        "imports_watched_folder",
        sa.Column("id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("root_identity", sa.String(), nullable=True),
        sa.Column("other_identity", sa.String(), nullable=True),
        sa.Column("disk_question_id", sa.Uuid(), nullable=True),
        sa.Column("state", sa.String(), nullable=False),
        sa.Column("state_since", sa.DateTime(timezone=True), nullable=True),
        sa.Column("loss_recorded", sa.Boolean(), nullable=False),
        sa.Column("last_scan_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_successful_scan_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("preview_accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("skipped", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("lost_since", sa.DateTime(timezone=True), nullable=True),
        sa.Column("lost_reason", sa.String(), nullable=True),
        sa.Column("reason_since", sa.DateTime(timezone=True), nullable=True),
        sa.Column("alerted_reason", sa.String(), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_imports_watched_folder")),
    )
    op.create_table(
        "imports_watched_subfolders",
        sa.Column("folder_id", sa.Uuid(), nullable=True),
        sa.Column("path", sa.String(), nullable=False),
        sa.Column("disk", sa.String(), nullable=True),
        sa.Column("other_disk", sa.String(), nullable=True),
        sa.Column("question_id", sa.Uuid(), nullable=True),
        sa.Column("state", sa.String(), nullable=False),
        sa.Column("lost_since", sa.DateTime(timezone=True), nullable=True),
        sa.Column("lost_reason", sa.String(), nullable=True),
        sa.Column("reason_since", sa.DateTime(timezone=True), nullable=True),
        sa.Column("alerted_reason", sa.String(), nullable=True),
        sa.Column("is_empty_confirmed", sa.Boolean(), nullable=False),
        sa.Column("is_gone_confirmed", sa.Boolean(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["folder_id"],
            ["imports_folders.id"],
            name=op.f("fk_imports_watched_subfolders_folder_id"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_imports_watched_subfolders")),
        sa.UniqueConstraint(
            "folder_id",
            "path",
            name=op.f("uq_imports_watched_subfolders_folder_id_path"),
            postgresql_nulls_not_distinct=True,
        ),
    )
    op.create_table(
        "imports_plates",
        sa.Column("project_id", sa.Uuid(), nullable=True),
        sa.Column("model_id", sa.Uuid(), nullable=False),
        sa.Column("slicer_plate_id", sa.String(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("source_key", sa.String(), nullable=True),
        sa.Column("objects", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("unassigned_objects", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["project_id"], ["imports_projects.id"], name=op.f("fk_imports_plates_project_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_imports_plates")),
        sa.UniqueConstraint(
            "project_id",
            "slicer_plate_id",
            name=op.f("uq_imports_plates_project_id_slicer_plate_id"),
        ),
        sa.UniqueConstraint("source_key", name=op.f("uq_imports_plates_source_key")),
    )
    op.create_index(
        op.f("ix_imports_plates_model_id"), "imports_plates", ["model_id"], unique=False
    )
    op.create_table(
        "imports_records",
        sa.Column("batch_id", sa.Uuid(), nullable=False),
        sa.Column("source", sa.String(), nullable=False),
        sa.Column("file_name", sa.String(), nullable=False),
        sa.Column("stored_file_id", sa.Uuid(), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("role", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("target_kind", sa.String(), nullable=False),
        sa.Column("target_model_id", sa.Uuid(), nullable=True),
        sa.Column("target_revision_id", sa.Uuid(), nullable=True),
        sa.Column("new_model_name", sa.String(), nullable=True),
        sa.Column("grouped", sa.Boolean(), nullable=False),
        sa.Column("starts_model", sa.Boolean(), nullable=False),
        sa.Column("keep_separate", sa.Boolean(), nullable=False),
        sa.Column("duplicate_of_id", sa.Uuid(), nullable=True),
        sa.Column("model_id", sa.Uuid(), nullable=True),
        sa.Column("revision_id", sa.Uuid(), nullable=True),
        sa.Column("model_file_id", sa.Uuid(), nullable=True),
        sa.Column("project_id", sa.Uuid(), nullable=True),
        sa.Column("job_id", sa.Uuid(), nullable=True),
        sa.Column("reason_code", sa.String(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("found", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "question", postgresql.JSONB(none_as_null=True, astext_type=sa.Text()), nullable=True
        ),
        sa.Column("watched_path", sa.Text(), nullable=True),
        sa.Column("displaced_file_id", sa.Uuid(), nullable=True),
        sa.Column("parts_not_in_file", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("waits_for_owner", sa.Boolean(), nullable=False),
        sa.Column("drop_id", sa.Uuid(), nullable=True),
        sa.Column("goes_with_id", sa.Uuid(), nullable=True),
        sa.Column("kept_apart", sa.Boolean(), nullable=False),
        sa.Column("draft", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("model_draft_id", sa.Uuid(), nullable=True),
        sa.Column("device", sa.String(), nullable=True),
        sa.Column("folder_id", sa.Uuid(), nullable=True),
        sa.Column("is_demo", sa.Boolean(), nullable=False),
        sa.Column("problem_limit", sa.BigInteger(), nullable=True),
        sa.Column("problem_measured", sa.BigInteger(), nullable=True),
        sa.Column("shape_matches", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("replaced_file", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("added_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("added_state", sa.String(), nullable=True),
        sa.Column(
            "added_before",
            postgresql.JSONB(none_as_null=True, astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column("gone_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["duplicate_of_id"],
            ["imports_records.id"],
            name=op.f("fk_imports_records_duplicate_of_id"),
        ),
        sa.ForeignKeyConstraint(
            ["project_id"], ["imports_projects.id"], name=op.f("fk_imports_records_project_id")
        ),
        sa.ForeignKeyConstraint(
            ["goes_with_id"], ["imports_records.id"], name=op.f("fk_imports_records_goes_with_id")
        ),
        sa.ForeignKeyConstraint(
            ["model_draft_id"],
            ["imports_model_drafts.id"],
            name=op.f("fk_imports_records_model_draft_id"),
        ),
        sa.ForeignKeyConstraint(
            ["folder_id"], ["imports_folders.id"], name=op.f("fk_imports_records_folder_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_imports_records")),
    )
    op.create_index(
        op.f("ix_imports_records_batch_id"), "imports_records", ["batch_id"], unique=False
    )
    op.create_index(
        op.f("ix_imports_records_model_id"), "imports_records", ["model_id"], unique=False
    )
    op.create_index(op.f("ix_imports_records_status"), "imports_records", ["status"], unique=False)
    op.create_index(
        op.f("ix_imports_records_stored_file_id"),
        "imports_records",
        ["stored_file_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_imports_records_drop_id"), "imports_records", ["drop_id"], unique=False
    )
    op.create_index(
        op.f("ix_imports_records_folder_id"), "imports_records", ["folder_id"], unique=False
    )
    op.create_index(
        op.f("ix_imports_records_goes_with_id"), "imports_records", ["goes_with_id"], unique=False
    )
    op.create_index(
        op.f("ix_imports_records_model_draft_id"),
        "imports_records",
        ["model_draft_id"],
        unique=False,
    )
    op.create_table(
        "imports_plate_contents",
        sa.Column("plate_id", sa.Uuid(), nullable=False),
        sa.Column("revision_id", sa.Uuid(), nullable=False),
        sa.Column("copies", sa.Integer(), nullable=False),
        sa.Column("channels", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.CheckConstraint("copies > 0", name=op.f("ck_imports_plate_contents_copies_positive")),
        sa.ForeignKeyConstraint(
            ["plate_id"], ["imports_plates.id"], name=op.f("fk_imports_plate_contents_plate_id")
        ),
        sa.PrimaryKeyConstraint("plate_id", "revision_id", name=op.f("pk_imports_plate_contents")),
    )
    op.create_index(
        op.f("ix_imports_plate_contents_revision_id"),
        "imports_plate_contents",
        ["revision_id"],
        unique=False,
    )
    op.create_table(
        "imports_objects",
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("key", sa.String(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("fingerprint", sa.String(), nullable=True),
        sa.Column("revision_id", sa.Uuid(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["project_id"], ["imports_projects.id"], name=op.f("fk_imports_objects_project_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_imports_objects")),
        sa.UniqueConstraint("project_id", "key", name=op.f("uq_imports_objects_project_id_key")),
    )
    op.create_table(
        "imports_slices",
        sa.Column("plate_id", sa.Uuid(), nullable=False),
        sa.Column("model_file_id", sa.Uuid(), nullable=False),
        sa.Column("stored_file_id", sa.Uuid(), nullable=False),
        sa.Column("is_current", sa.Boolean(), nullable=False),
        sa.Column("has_printable_payload", sa.Boolean(), nullable=False),
        sa.Column("payload_sha256", sa.String(), nullable=True),
        sa.Column("printer_model", sa.String(), nullable=True),
        sa.Column("nozzle_mm", sa.Numeric(precision=12, scale=3), nullable=True),
        sa.Column("bed_type", sa.String(), nullable=True),
        sa.Column("layer_height_mm", sa.Numeric(precision=12, scale=3), nullable=True),
        sa.Column("authoring_tool", sa.String(), nullable=True),
        sa.Column("estimate_tool", sa.String(), nullable=True),
        sa.Column("contents", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["plate_id"], ["imports_plates.id"], name=op.f("fk_imports_slices_plate_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_imports_slices")),
        sa.UniqueConstraint(
            "plate_id", "model_file_id", name=op.f("uq_imports_slices_plate_id_model_file_id")
        ),
    )
    op.create_index(
        op.f("ix_imports_slices_payload_sha256"), "imports_slices", ["payload_sha256"], unique=False
    )
    op.create_index(
        "uq_imports_slices_current",
        "imports_slices",
        ["plate_id"],
        unique=True,
        postgresql_where=sa.text("is_current"),
    )
    op.create_table(
        "imports_figures",
        sa.Column("plate_id", sa.Uuid(), nullable=False),
        sa.Column("slice_id", sa.Uuid(), nullable=True),
        sa.Column("model_file_id", sa.Uuid(), nullable=True),
        sa.Column("source", sa.String(), nullable=False),
        sa.Column("origin", sa.String(), nullable=False),
        sa.Column("channels", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("total_grams", sa.Numeric(precision=12, scale=3), nullable=True),
        sa.Column("duration_s", sa.Integer(), nullable=True),
        sa.Column("grams_include_waste", sa.Boolean(), nullable=True),
        sa.Column("conflicts", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("colour_change_waste", sa.String(), nullable=True),
        sa.Column("for_filaments", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("place", sa.String(), nullable=True),
        sa.Column("is_in_use", sa.Boolean(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["plate_id"], ["imports_plates.id"], name=op.f("fk_imports_figures_plate_id")
        ),
        sa.ForeignKeyConstraint(
            ["slice_id"], ["imports_slices.id"], name=op.f("fk_imports_figures_slice_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_imports_figures")),
    )
    op.create_index(
        op.f("ix_imports_figures_plate_id"), "imports_figures", ["plate_id"], unique=False
    )
    op.create_index(
        op.f("ix_imports_figures_model_file_id"), "imports_figures", ["model_file_id"], unique=False
    )
    op.create_index(
        "uq_imports_figures_in_use",
        "imports_figures",
        ["plate_id"],
        unique=True,
        postgresql_where=sa.text("is_in_use"),
    )
    op.create_table(
        "imports_plate_events",
        sa.Column("plate_id", sa.Uuid(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("actor", sa.String(), nullable=False),
        sa.Column("task", sa.Uuid(), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("undone_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["plate_id"], ["imports_plates.id"], name=op.f("fk_imports_plate_events_plate_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_imports_plate_events")),
        sa.UniqueConstraint(
            "plate_id", "number", name=op.f("uq_imports_plate_events_plate_id_number")
        ),
    )
    op.create_index(
        op.f("ix_imports_plate_events_task"), "imports_plate_events", ["task"], unique=False
    )
    op.create_table(
        "imports_plate_states",
        sa.Column("plate_id", sa.Uuid(), nullable=False),
        sa.Column("state", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("last_number", sa.Integer(), nullable=False),
        sa.Column("has_open_question", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(
            ["plate_id"], ["imports_plates.id"], name=op.f("fk_imports_plate_states_plate_id")
        ),
        sa.PrimaryKeyConstraint("plate_id", name=op.f("pk_imports_plate_states")),
    )
    op.create_index(
        op.f("ix_imports_plate_states_has_open_question"),
        "imports_plate_states",
        ["has_open_question"],
        unique=False,
    )
    op.create_table(
        "imports_shapes",
        sa.Column("fingerprint", sa.String(), nullable=False),
        sa.Column("same_as", sa.String(), nullable=True),
        sa.Column("triangle_count", sa.Integer(), nullable=True),
        sa.Column("shortest_mm", sa.Numeric(precision=14, scale=4), nullable=True),
        sa.Column("middle_mm", sa.Numeric(precision=14, scale=4), nullable=True),
        sa.Column("longest_mm", sa.Numeric(precision=14, scale=4), nullable=True),
        sa.Column("stored_file_id", sa.Uuid(), nullable=True),
        sa.Column("file_name", sa.String(), nullable=True),
        sa.Column("object_key", sa.String(), nullable=True),
        sa.ForeignKeyConstraint(
            ["same_as"], ["imports_shapes.fingerprint"], name=op.f("fk_imports_shapes_same_as")
        ),
        sa.PrimaryKeyConstraint("fingerprint", name=op.f("pk_imports_shapes")),
    )
    op.create_index(
        op.f("ix_imports_shapes_longest_mm"), "imports_shapes", ["longest_mm"], unique=False
    )
    op.create_index(
        op.f("ix_imports_shapes_triangle_count"), "imports_shapes", ["triangle_count"], unique=False
    )
    op.create_table(
        "imports_revision_shapes",
        sa.Column("revision_id", sa.Uuid(), nullable=False),
        sa.Column("model_file_id", sa.Uuid(), nullable=False),
        sa.Column("shapes", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("batch_id", sa.Uuid(), nullable=True),
        sa.Column("added_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("has_save_date", sa.Boolean(), nullable=False),
        sa.Column("is_accepted_beside", sa.Boolean(), nullable=False),
        sa.Column("gone_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_imports_revision_shapes")),
        sa.UniqueConstraint(
            "revision_id",
            "model_file_id",
            "is_accepted_beside",
            name=op.f("uq_imports_revision_shapes_file"),
        ),
    )
    op.create_index(
        op.f("ix_imports_revision_shapes_revision_id"),
        "imports_revision_shapes",
        ["revision_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_imports_revision_shapes_model_file_id"),
        "imports_revision_shapes",
        ["model_file_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_imports_revision_shapes_model_file_id"), table_name="imports_revision_shapes"
    )
    op.drop_index(
        op.f("ix_imports_revision_shapes_revision_id"), table_name="imports_revision_shapes"
    )
    op.drop_table("imports_revision_shapes")
    op.drop_index(op.f("ix_imports_shapes_triangle_count"), table_name="imports_shapes")
    op.drop_index(op.f("ix_imports_shapes_longest_mm"), table_name="imports_shapes")
    op.drop_table("imports_shapes")
    op.drop_index(
        op.f("ix_imports_plate_states_has_open_question"), table_name="imports_plate_states"
    )
    op.drop_table("imports_plate_states")
    op.drop_index(op.f("ix_imports_plate_events_task"), table_name="imports_plate_events")
    op.drop_table("imports_plate_events")
    op.drop_index(
        "uq_imports_figures_in_use",
        table_name="imports_figures",
        postgresql_where=sa.text("is_in_use"),
    )
    op.drop_index(op.f("ix_imports_figures_model_file_id"), table_name="imports_figures")
    op.drop_index(op.f("ix_imports_figures_plate_id"), table_name="imports_figures")
    op.drop_table("imports_figures")
    op.drop_index(
        "uq_imports_slices_current",
        table_name="imports_slices",
        postgresql_where=sa.text("is_current"),
    )
    op.drop_index(op.f("ix_imports_slices_payload_sha256"), table_name="imports_slices")
    op.drop_table("imports_slices")
    op.drop_table("imports_objects")
    op.drop_index(
        op.f("ix_imports_plate_contents_revision_id"), table_name="imports_plate_contents"
    )
    op.drop_table("imports_plate_contents")
    op.drop_index(op.f("ix_imports_records_stored_file_id"), table_name="imports_records")
    op.drop_index(op.f("ix_imports_records_status"), table_name="imports_records")
    op.drop_index(op.f("ix_imports_records_model_id"), table_name="imports_records")
    op.drop_index(op.f("ix_imports_records_batch_id"), table_name="imports_records")
    op.drop_index(op.f("ix_imports_records_model_draft_id"), table_name="imports_records")
    op.drop_index(op.f("ix_imports_records_goes_with_id"), table_name="imports_records")
    op.drop_index(op.f("ix_imports_records_folder_id"), table_name="imports_records")
    op.drop_index(op.f("ix_imports_records_drop_id"), table_name="imports_records")
    op.drop_table("imports_records")
    op.drop_index(op.f("ix_imports_plates_model_id"), table_name="imports_plates")
    op.drop_table("imports_plates")
    op.drop_table("imports_watched_subfolders")
    op.drop_table("imports_watched_folder")
    op.drop_index(op.f("ix_imports_watched_files_sha256"), table_name="imports_watched_files")
    op.drop_index("uq_imports_watched_files_path", table_name="imports_watched_files")
    op.drop_table("imports_watched_files")
    op.drop_index(op.f("ix_imports_projects_model_id"), table_name="imports_projects")
    op.drop_index(op.f("ix_imports_projects_fingerprint"), table_name="imports_projects")
    op.drop_table("imports_projects")
    op.drop_index(op.f("ix_imports_model_drafts_model_id"), table_name="imports_model_drafts")
    op.drop_table("imports_model_drafts")
    op.drop_table("imports_checker")
    op.drop_index(op.f("ix_imports_turned_down_folder_id"), table_name="imports_turned_down")
    op.drop_table("imports_turned_down")
    op.drop_index(
        "uq_imports_left_out_place",
        table_name="imports_left_out",
        postgresql_where=sa.text("sha256 IS NULL"),
    )
    op.drop_index(
        "uq_imports_left_out_content",
        table_name="imports_left_out",
        postgresql_where=sa.text("sha256 IS NOT NULL"),
    )
    op.drop_index(op.f("ix_imports_left_out_folder_id"), table_name="imports_left_out")
    op.drop_table("imports_left_out")
    op.drop_table("imports_first_looks")
    op.drop_index(op.f("ix_imports_folders_next_check_at"), table_name="imports_folders")
    op.drop_table("imports_folders")

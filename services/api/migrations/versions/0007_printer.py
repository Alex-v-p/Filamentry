"""printer (owner: B8)

Reserved for its module during the first build, so parallel work keeps one Alembic head. The owning
slice fills it in. Once released it is frozen like any other revision.

Revision ID: 0007_printer
Revises: 0006_planner
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0007_printer"
down_revision = "0006_planner"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "printer_printers",
        sa.Column("key", sa.String(), nullable=False),
        sa.Column("provider", sa.String(), nullable=False),
        sa.Column("display_name", sa.String(), nullable=False),
        sa.Column("simulated", sa.Boolean(), nullable=False),
        sa.Column("has_recording_clock", sa.Boolean(), nullable=False),
        sa.Column("verified_hardware", sa.Boolean(), nullable=False),
        sa.Column(
            "capabilities",
            postgresql.JSONB(none_as_null=True, astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("configured", sa.Boolean(), nullable=False),
        sa.Column("paused", sa.Boolean(), nullable=False),
        sa.Column("paused_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("clock_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("clock_wall_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "provider_state",
            postgresql.JSONB(none_as_null=True, astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("watch_started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_contact_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_success_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.String(), nullable=True),
        sa.Column("last_error_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("consecutive_failures", sa.Integer(), nullable=False),
        sa.Column("reconnect_count", sa.Integer(), nullable=False),
        sa.Column("retry_after", sa.DateTime(timezone=True), nullable=True),
        sa.Column("camera_failures", sa.Integer(), nullable=False),
        sa.Column("camera_retry_after", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "diagnostics",
            postgresql.JSONB(none_as_null=True, astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("last_problem", sa.String(), nullable=True),
        sa.Column("camera_last_problem", sa.String(), nullable=True),
        sa.Column("status_last_contact_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("camera_last_contact_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("full_tries", sa.Integer(), nullable=False),
        sa.Column("look_now_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("unreadable_frames", sa.Integer(), nullable=False),
        sa.Column("picture_wanted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "signals", postgresql.JSONB(none_as_null=True, astext_type=sa.Text()), nullable=False
        ),
        sa.Column("last_observed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("camera_missing", sa.Boolean(), nullable=False),
        sa.Column("frame_key", sa.String(), nullable=True),
        sa.Column("frame_key_since", sa.DateTime(timezone=True), nullable=True),
        sa.Column("telemetry_good_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("telemetry_good_since", sa.DateTime(timezone=True), nullable=True),
        sa.Column("telemetry_outage_open", sa.Boolean(), nullable=False),
        sa.Column("camera_good_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("camera_good_since", sa.DateTime(timezone=True), nullable=True),
        sa.Column("camera_outage_open", sa.Boolean(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_printer_printers")),
        sa.UniqueConstraint("key", name=op.f("uq_printer_printers_key")),
    )
    op.create_table(
        "printer_frames",
        sa.Column("printer_id", sa.Uuid(), nullable=False),
        sa.Column("frame_key", sa.String(), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("device_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("media_type", sa.String(), nullable=False),
        sa.Column("file_name", sa.String(), nullable=False),
        sa.Column("simulated", sa.Boolean(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["printer_id"], ["printer_printers.id"], name=op.f("fk_printer_frames_printer_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_printer_frames")),
    )
    op.create_index(
        "ix_printer_frames_printer_id_received_at",
        "printer_frames",
        ["printer_id", "received_at"],
        unique=False,
    )
    op.create_table(
        "printer_jobs",
        sa.Column("printer_id", sa.Uuid(), nullable=False),
        sa.Column("external_id", sa.String(), nullable=True),
        sa.Column("occurrence", sa.Integer(), nullable=False),
        sa.Column("print_number", sa.Integer(), nullable=True),
        sa.Column("label", sa.String(), nullable=True),
        sa.Column("nominal_duration_s", sa.Integer(), nullable=True),
        sa.Column("payload_sha256", sa.String(), nullable=True),
        sa.Column(
            "channels",
            postgresql.JSONB(none_as_null=True, astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_state", sa.String(), nullable=False),
        sa.Column("last_progress_pct", sa.Double(), nullable=True),
        sa.Column("last_elapsed_s", sa.Integer(), nullable=True),
        sa.Column("expected_finish_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["printer_id"], ["printer_printers.id"], name=op.f("fk_printer_jobs_printer_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_printer_jobs")),
    )
    op.create_index(
        "ix_printer_jobs_printer_id_last_seen_at",
        "printer_jobs",
        ["printer_id", "last_seen_at"],
        unique=False,
    )
    op.create_index(
        "uq_printer_jobs_identity",
        "printer_jobs",
        ["printer_id", "external_id", "occurrence"],
        unique=True,
        postgresql_where=sa.text("external_id IS NOT NULL"),
    )
    op.create_table(
        "printer_observations",
        sa.Column("printer_id", sa.Uuid(), nullable=False),
        sa.Column("observation_key", sa.String(), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(), nullable=True),
        sa.Column("raw_status", sa.String(), nullable=True),
        sa.Column("progress_pct", sa.Double(), nullable=True),
        sa.Column("remaining_s", sa.Integer(), nullable=True),
        sa.Column("nozzle_c", sa.Double(), nullable=True),
        sa.Column("bed_c", sa.Double(), nullable=True),
        sa.Column("job_external_id", sa.String(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["printer_id"], ["printer_printers.id"], name=op.f("fk_printer_observations_printer_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_printer_observations")),
        sa.UniqueConstraint(
            "printer_id",
            "observation_key",
            name=op.f("uq_printer_observations_printer_id_observation_key"),
        ),
    )
    op.create_index(
        "ix_printer_observations_printer_id_observed_at",
        "printer_observations",
        ["printer_id", "observed_at"],
        unique=False,
    )
    op.create_table(
        "printer_attempts",
        sa.Column("printer_id", sa.Uuid(), nullable=True),
        sa.Column("observed_job_id", sa.Uuid(), nullable=True),
        sa.Column("origin", sa.String(), nullable=False),
        sa.Column("state", sa.String(), nullable=False),
        sa.Column("label", sa.String(), nullable=True),
        sa.Column("simulated", sa.Boolean(), nullable=False),
        sa.Column("logged_on_recording_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("plate_id", sa.Uuid(), nullable=True),
        sa.Column("planned_run_id", sa.Uuid(), nullable=True),
        sa.Column("photo_file_id", sa.Uuid(), nullable=True),
        sa.Column("photo_media_type", sa.String(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ended_after", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ended_by", sa.DateTime(timezone=True), nullable=True),
        sa.Column("elapsed_s", sa.Integer(), nullable=True),
        sa.Column("start_is", sa.String(), nullable=True),
        sa.Column("started_after", sa.DateTime(timezone=True), nullable=True),
        sa.Column("joined_late", sa.Boolean(), nullable=False),
        sa.Column("possible_duplicate", sa.Boolean(), nullable=False),
        sa.Column("reported_to_library", sa.Boolean(), nullable=False),
        sa.Column("merged_into_id", sa.Uuid(), nullable=True),
        sa.Column("contents_known", sa.Boolean(), nullable=False),
        sa.Column("kept_picture_name", sa.String(), nullable=True),
        sa.Column("kept_picture_media_type", sa.String(), nullable=True),
        sa.Column("kept_picture_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("removed_from_run_id", sa.Uuid(), nullable=True),
        sa.Column("form_folded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("owner_result", sa.String(), nullable=True),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "waiting_result",
            postgresql.JSONB(none_as_null=True, astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column("waiting_because", sa.String(), nullable=True),
        sa.Column(
            "start_estimates",
            postgresql.JSONB(none_as_null=True, astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("usage_confirmed", sa.Boolean(), nullable=False),
        sa.Column("settlement_complete", sa.Boolean(), nullable=False),
        sa.Column("settlement_number", sa.Integer(), nullable=True),
        sa.Column("usage_lines", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("known_when_named", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("history_grams", sa.Numeric(precision=12, scale=3), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["merged_into_id"],
            ["printer_attempts.id"],
            name=op.f("fk_printer_attempts_merged_into_id"),
        ),
        sa.ForeignKeyConstraint(
            ["observed_job_id"],
            ["printer_jobs.id"],
            name=op.f("fk_printer_attempts_observed_job_id"),
        ),
        sa.ForeignKeyConstraint(
            ["printer_id"], ["printer_printers.id"], name=op.f("fk_printer_attempts_printer_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_printer_attempts")),
    )
    op.create_index(
        op.f("ix_printer_attempts_observed_job_id"),
        "printer_attempts",
        ["observed_job_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_printer_attempts_merged_into_id"),
        "printer_attempts",
        ["merged_into_id"],
        unique=False,
    )
    op.create_index(
        "ix_printer_attempts_printer_id_state",
        "printer_attempts",
        ["printer_id", "state"],
        unique=False,
    )
    op.create_index(
        "uq_printer_attempts_open_observed",
        "printer_attempts",
        ["printer_id"],
        unique=True,
        postgresql_where=sa.text(
            "state = 'running' AND observed_job_id IS NOT NULL AND merged_into_id IS NULL"
        ),
    )
    op.create_index(
        "uq_printer_attempts_planned_run_id", "printer_attempts", ["planned_run_id"], unique=True
    )
    op.create_table(
        "printer_attempt_contents",
        sa.Column("attempt_id", sa.Uuid(), nullable=False),
        sa.Column("revision_id", sa.Uuid(), nullable=False),
        sa.Column("model_name", sa.String(), nullable=True),
        sa.Column("part_name", sa.String(), nullable=True),
        sa.Column("revision_label", sa.String(), nullable=True),
        sa.Column("copies", sa.Integer(), nullable=False),
        sa.Column("good", sa.Integer(), nullable=True),
        sa.Column("failed", sa.Integer(), nullable=True),
        sa.Column("fit", sa.String(), nullable=True),
        sa.Column("fit_before", sa.String(), nullable=True),
        sa.ForeignKeyConstraint(
            ["attempt_id"],
            ["printer_attempts.id"],
            name=op.f("fk_printer_attempt_contents_attempt_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "attempt_id", "revision_id", name=op.f("pk_printer_attempt_contents")
        ),
    )
    op.create_table(
        "printer_matches",
        sa.Column("attempt_id", sa.Uuid(), nullable=False),
        sa.Column("plate_id", sa.Uuid(), nullable=True),
        sa.Column("method", sa.String(), nullable=False),
        sa.Column(
            "evidence", postgresql.JSONB(none_as_null=True, astext_type=sa.Text()), nullable=False
        ),
        sa.Column("confirmed_by", sa.String(), nullable=False),
        sa.Column("undone_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["attempt_id"], ["printer_attempts.id"], name=op.f("fk_printer_matches_attempt_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_printer_matches")),
    )
    op.create_index(
        "uq_printer_matches_active",
        "printer_matches",
        ["attempt_id"],
        unique=True,
        postgresql_where=sa.text("undone_at IS NULL"),
    )

    op.create_table(
        "printer_attempt_slots",
        sa.Column("attempt_id", sa.Uuid(), nullable=False),
        sa.Column("channel", sa.Integer(), nullable=False),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["attempt_id"],
            ["printer_attempts.id"],
            name=op.f("fk_printer_attempt_slots_attempt_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("attempt_id", "channel", name=op.f("pk_printer_attempt_slots")),
    )
    op.create_table(
        "printer_attempt_jobs",
        sa.Column("attempt_id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["attempt_id"],
            ["printer_attempts.id"],
            name=op.f("fk_printer_attempt_jobs_attempt_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["job_id"], ["printer_jobs.id"], name=op.f("fk_printer_attempt_jobs_job_id")
        ),
        sa.PrimaryKeyConstraint("attempt_id", "job_id", name=op.f("pk_printer_attempt_jobs")),
    )
    op.create_table(
        "printer_print_pairs",
        sa.Column("first_id", sa.Uuid(), nullable=False),
        sa.Column("second_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["first_id"],
            ["printer_attempts.id"],
            name=op.f("fk_printer_print_pairs_first_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["second_id"],
            ["printer_attempts.id"],
            name=op.f("fk_printer_print_pairs_second_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("first_id", "second_id", name=op.f("pk_printer_print_pairs")),
    )
    op.create_table(
        "printer_undo_steps",
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("event_id", sa.Uuid(), nullable=True),
        sa.Column("before", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "after", postgresql.JSONB(none_as_null=True, astext_type=sa.Text()), nullable=False
        ),
        sa.Column("undone_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_printer_undo_steps")),
    )
    op.create_index(
        op.f("ix_printer_undo_steps_event_id"), "printer_undo_steps", ["event_id"], unique=False
    )
    op.create_table(
        "printer_loose_photos",
        sa.Column("file_id", sa.Uuid(), nullable=False),
        sa.Column("media_type", sa.String(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_printer_loose_photos")),
    )
    op.create_table(
        "printer_stretches",
        sa.Column("printer_id", sa.Uuid(), nullable=False),
        sa.Column("attempt_id", sa.Uuid(), nullable=True),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("began_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "values", postgresql.JSONB(none_as_null=True, astext_type=sa.Text()), nullable=False
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["attempt_id"], ["printer_attempts.id"], name=op.f("fk_printer_stretches_attempt_id")
        ),
        sa.ForeignKeyConstraint(
            ["printer_id"], ["printer_printers.id"], name=op.f("fk_printer_stretches_printer_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_printer_stretches")),
        sa.UniqueConstraint(
            "printer_id",
            "kind",
            "began_at",
            name=op.f("uq_printer_stretches_printer_id_kind_began_at"),
        ),
    )
    op.create_index(
        "ix_printer_stretches_attempt_id_began_at",
        "printer_stretches",
        ["attempt_id", "began_at"],
        unique=False,
    )
    op.create_index(
        "ix_printer_stretches_open",
        "printer_stretches",
        ["printer_id"],
        unique=False,
        postgresql_where=sa.text("ended_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_index(
        "ix_printer_stretches_open",
        table_name="printer_stretches",
        postgresql_where=sa.text("ended_at IS NULL"),
    )
    op.drop_index("ix_printer_stretches_attempt_id_began_at", table_name="printer_stretches")
    op.drop_table("printer_stretches")
    op.drop_table("printer_loose_photos")
    op.drop_index(op.f("ix_printer_undo_steps_event_id"), table_name="printer_undo_steps")
    op.drop_table("printer_undo_steps")
    op.drop_table("printer_print_pairs")
    op.drop_table("printer_attempt_jobs")
    op.drop_table("printer_attempt_slots")
    op.drop_index(
        "uq_printer_matches_active",
        table_name="printer_matches",
        postgresql_where=sa.text("undone_at IS NULL"),
    )
    op.drop_table("printer_matches")
    op.drop_table("printer_attempt_contents")
    op.drop_index("uq_printer_attempts_planned_run_id", table_name="printer_attempts")
    op.drop_index(
        "uq_printer_attempts_open_observed",
        table_name="printer_attempts",
        postgresql_where=sa.text(
            "state = 'running' AND observed_job_id IS NOT NULL AND merged_into_id IS NULL"
        ),
    )
    op.drop_index("ix_printer_attempts_printer_id_state", table_name="printer_attempts")
    op.drop_index(op.f("ix_printer_attempts_observed_job_id"), table_name="printer_attempts")
    op.drop_index(op.f("ix_printer_attempts_merged_into_id"), table_name="printer_attempts")
    op.drop_table("printer_attempts")
    op.drop_index(
        "ix_printer_observations_printer_id_observed_at", table_name="printer_observations"
    )
    op.drop_table("printer_observations")
    op.drop_index(
        "uq_printer_jobs_identity",
        table_name="printer_jobs",
        postgresql_where=sa.text("external_id IS NOT NULL"),
    )
    op.drop_index("ix_printer_jobs_printer_id_last_seen_at", table_name="printer_jobs")
    op.drop_table("printer_jobs")
    op.drop_index("ix_printer_frames_printer_id_received_at", table_name="printer_frames")
    op.drop_table("printer_frames")
    op.drop_table("printer_printers")

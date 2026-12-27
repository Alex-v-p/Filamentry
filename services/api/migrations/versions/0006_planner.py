"""planner (owner: B7)

Reserved for its module during the first build, so parallel work keeps one Alembic head. The owning
slice fills it in. Once released it is frozen like any other revision.

Revision ID: 0006_planner
Revises: 0005_spools
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0006_planner"
down_revision = "0005_spools"
branch_labels = None
depends_on = None


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "planner_settings",
        sa.Column("id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("weekday_hours", JSONB(), nullable=True),
        sa.Column("weekend_hours", JSONB(), nullable=True),
        sa.Column("hour_sources", JSONB(), nullable=False),
        sa.Column("sleep_from", sa.String(5), nullable=False),
        sa.Column("sleep_until", sa.String(5), nullable=False),
        sa.Column("prints_may_run_overnight", sa.Boolean(), nullable=False),
        sa.Column("avoid_night_ends", sa.Boolean(), nullable=False),
        sa.Column("fewer_loads", sa.Boolean(), nullable=False),
        sa.Column("avoid_leftovers", sa.Boolean(), nullable=False),
        sa.Column("avoid_leftovers_since_version", sa.Integer(), nullable=True),
        sa.Column("finish_later_s", sa.Integer(), nullable=False),
        sa.Column("swap_time_s", sa.Integer(), nullable=False),
        sa.Column("extra_percent", sa.Numeric(4, 1), nullable=False),
        sa.Column("extra_g", sa.Numeric(4, 1), nullable=False),
        sa.Column("sample_removals", sa.Integer(), nullable=False),
        sa.Column("updated_by", sa.String(10), nullable=True),
        *_timestamps(),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_planner_settings")),
        sa.CheckConstraint("id = 1", name=op.f("ck_planner_settings_only_one")),
        sa.CheckConstraint(
            "finish_later_s BETWEEN 0 AND 14400",
            name=op.f("ck_planner_settings_finish_later_in_range"),
        ),
        sa.CheckConstraint(
            "swap_time_s BETWEEN 0 AND 7200",
            name=op.f("ck_planner_settings_swap_time_in_range"),
        ),
        sa.CheckConstraint(
            "extra_percent BETWEEN 0 AND 50",
            name=op.f("ck_planner_settings_extra_percent_in_range"),
        ),
        sa.CheckConstraint(
            "extra_g BETWEEN 0 AND 50", name=op.f("ck_planner_settings_extra_g_in_range")
        ),
    )
    op.create_table(
        "planner_dates",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(4), nullable=False),
        sa.Column("first_day", sa.Date(), nullable=False),
        sa.Column("from_time", sa.String(5), nullable=False),
        sa.Column("last_day", sa.Date(), nullable=False),
        sa.Column("until_time", sa.String(5), nullable=False),
        sa.Column("is_demo", sa.Boolean(), nullable=False),
        *_timestamps(),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_planner_dates")),
        sa.CheckConstraint("kind IN ('away', 'home')", name=op.f("ck_planner_dates_kind_known")),
        sa.CheckConstraint("last_day >= first_day", name=op.f("ck_planner_dates_ends_after_start")),
    )
    op.create_table(
        "planner_projects",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("model_id", sa.Uuid(), nullable=False),
        sa.Column("sets", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(10), nullable=False),
        sa.Column("stopped_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deadline_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("when_late", sa.String(12), nullable=True),
        *_timestamps(),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_planner_projects")),
        sa.CheckConstraint(
            "state IN ('open', 'stopped', 'finished')", name=op.f("ck_planner_projects_state_known")
        ),
        sa.CheckConstraint("sets >= 1", name=op.f("ck_planner_projects_at_least_one_set")),
        sa.CheckConstraint(
            "when_late IN ('plan_anyway', 'do_not_plan')",
            name=op.f("ck_planner_projects_when_late_known"),
        ),
    )
    op.create_index(op.f("ix_planner_projects_model_id"), "planner_projects", ["model_id"])
    op.create_table(
        "planner_project_parts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("part_id", sa.Uuid(), nullable=False),
        sa.Column("revision_id", sa.Uuid(), nullable=False),
        sa.Column("needed", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("is_included", sa.Boolean(), nullable=False),
        sa.Column("accepted_filaments", JSONB(), nullable=True),
        sa.Column("matching_group", sa.String(120), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_planner_project_parts")),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["planner_projects.id"],
            name=op.f("fk_planner_project_parts_project_id"),
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "project_id", "part_id", name=op.f("uq_planner_project_parts_project_id_part_id")
        ),
        sa.CheckConstraint(
            "needed >= 1", name=op.f("ck_planner_project_parts_at_least_one_needed")
        ),
    )
    op.create_table(
        "planner_project_plates",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("plate_id", sa.Uuid(), nullable=False),
        sa.Column("copies", sa.Integer(), nullable=False),
        sa.Column("is_optional", sa.Boolean(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("overnight", sa.String(8), nullable=False),
        sa.Column("filament_rules", JSONB(), nullable=True),
        sa.Column("is_removed", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_planner_project_plates")),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["planner_projects.id"],
            name=op.f("fk_planner_project_plates_project_id"),
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "project_id", "plate_id", name=op.f("uq_planner_project_plates_project_id_plate_id")
        ),
        sa.CheckConstraint(
            "copies BETWEEN 1 AND 99", name=op.f("ck_planner_project_plates_copies_in_range")
        ),
        sa.CheckConstraint(
            "overnight IN ('as_rules', 'always', 'never')",
            name=op.f("ck_planner_project_plates_overnight_known"),
        ),
    )
    op.create_table(
        "planner_runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=True),
        sa.Column("plate_id", sa.Uuid(), nullable=False),
        sa.Column("copy_number", sa.Integer(), nullable=False),
        sa.Column("try_number", sa.Integer(), nullable=False),
        sa.Column("retry_of_id", sa.Uuid(), nullable=True),
        sa.Column("is_demo", sa.Boolean(), nullable=False),
        sa.Column("is_left_out", sa.Boolean(), nullable=False),
        sa.Column("chosen_spools", JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_planner_runs")),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["planner_projects.id"],
            name=op.f("fk_planner_runs_project_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["retry_of_id"],
            ["planner_runs.id"],
            name=op.f("fk_planner_runs_retry_of_id"),
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "project_id",
            "plate_id",
            "copy_number",
            "try_number",
            name=op.f("uq_planner_runs_project_id_plate_id_copy_number_try_number"),
        ),
        sa.CheckConstraint(
            "copy_number >= 1 AND try_number >= 1", name=op.f("ck_planner_runs_counted_from_one")
        ),
    )
    _create_plans()


def _create_plans() -> None:
    """Plans, calculations, the draft and pieces (``planner/plan_models.py``)."""
    op.create_table(
        "planner_calculations",
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("state", sa.String(10), nullable=False),
        sa.Column("request", JSONB(), nullable=False),
        sa.Column("input_fingerprint", sa.String(), nullable=True),
        sa.Column("limit_s", sa.Integer(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("steps", sa.Integer(), nullable=True),
        sa.Column("stopped_by_clock", sa.Boolean(), nullable=False),
        sa.Column("outcome", sa.String(20), nullable=True),
        sa.Column("result", JSONB(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "(state = 'done') = (outcome IS NOT NULL)",
            name=op.f("ck_planner_calculations_done_has_an_outcome"),
        ),
        sa.CheckConstraint(
            "kind IN ('proposal', 'nights')", name=op.f("ck_planner_calculations_kind_known")
        ),
        sa.CheckConstraint(
            "state IN ('waiting', 'running', 'done', 'cancelled', 'replaced', 'failed')",
            name=op.f("ck_planner_calculations_state_known"),
        ),
        sa.CheckConstraint("limit_s > 0", name=op.f("ck_planner_calculations_has_a_limit")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_planner_calculations")),
    )
    op.create_index(
        "uq_planner_calculations_busy",
        "planner_calculations",
        ["kind"],
        unique=True,
        postgresql_where=sa.text("state IN ('waiting', 'running')"),
    )
    op.create_table(
        "planner_draft",
        sa.Column("id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.CheckConstraint("id = 1", name=op.f("ck_planner_draft_only_one")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_planner_draft")),
    )
    op.create_table(
        "planner_reminders",
        sa.Column("run_id", sa.Uuid(), nullable=True),
        sa.Column("attempt_id", sa.Uuid(), nullable=True),
        sa.Column("spool_id", sa.Uuid(), nullable=False),
        sa.Column("raised_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("done_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("done_how", sa.String(9), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "done_how IN ('weighed', 'confirmed')", name=op.f("ck_planner_reminders_done_how_known")
        ),
        sa.CheckConstraint(
            "(done_at IS NULL) = (done_how IS NULL)",
            name=op.f("ck_planner_reminders_done_has_a_reason"),
        ),
        sa.CheckConstraint(
            "(run_id IS NULL) <> (attempt_id IS NULL)",
            name=op.f("ck_planner_reminders_about_one_print"),
        ),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["planner_runs.id"],
            name=op.f("fk_planner_reminders_run_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_planner_reminders")),
        sa.UniqueConstraint(
            "attempt_id", "spool_id", name=op.f("uq_planner_reminders_attempt_id_spool_id")
        ),
        sa.UniqueConstraint(
            "run_id", "spool_id", name=op.f("uq_planner_reminders_run_id_spool_id")
        ),
    )
    op.create_table(
        "planner_seen_notes",
        sa.Column("note", sa.String(24), nullable=False),
        sa.Column("key", sa.String(120), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_planner_seen_notes")),
        sa.UniqueConstraint("note", "key", name=op.f("uq_planner_seen_notes_note_key")),
    )
    op.create_table(
        "planner_draft_changes",
        sa.Column("field", sa.String(120), nullable=False),
        sa.Column("kind", sa.String(14), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=True),
        sa.Column("value", JSONB(), nullable=False),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["planner_projects.id"],
            name=op.f("fk_planner_draft_changes_project_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("field", name=op.f("pk_planner_draft_changes")),
    )
    op.create_table(
        "planner_pieces",
        sa.Column("attempt_id", sa.Uuid(), nullable=False),
        sa.Column("revision_id", sa.Uuid(), nullable=False),
        sa.Column("piece_number", sa.Integer(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("reason", sa.String(14), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "reason IN ('planned', 'printed_before', 'moved')",
            name=op.f("ck_planner_pieces_reason_known"),
        ),
        sa.CheckConstraint("piece_number >= 1", name=op.f("ck_planner_pieces_counted_from_one")),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["planner_projects.id"],
            name=op.f("fk_planner_pieces_project_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_planner_pieces")),
        sa.UniqueConstraint(
            "attempt_id",
            "revision_id",
            "piece_number",
            name=op.f("uq_planner_pieces_attempt_id_revision_id_piece_number"),
        ),
    )
    op.create_index(
        op.f("ix_planner_pieces_project_id"), "planner_pieces", ["project_id"], unique=False
    )
    op.create_table(
        "planner_plans",
        sa.Column("state", sa.String(12), nullable=False),
        sa.Column("number", sa.Integer(), nullable=True),
        sa.Column("is_demo", sa.Boolean(), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("previous_plan_id", sa.Uuid(), nullable=True),
        sa.Column("calculation_id", sa.Uuid(), nullable=True),
        sa.Column("causes", JSONB(), nullable=False),
        sa.Column("about_project_id", sa.Uuid(), nullable=True),
        sa.Column("about_plate_id", sa.Uuid(), nullable=True),
        sa.Column("first_project_id", sa.Uuid(), nullable=True),
        sa.Column("is_proven", sa.Boolean(), nullable=False),
        sa.Column("basis_fingerprint", sa.String(), nullable=False),
        sa.Column("basis", JSONB(), nullable=False),
        sa.Column("settings_version", sa.Integer(), nullable=False),
        sa.Column("settings", JSONB(), nullable=False),
        sa.Column("draft_version", sa.Integer(), nullable=False),
        sa.Column("draft", JSONB(), nullable=False),
        sa.Column("night_switches", JSONB(), nullable=True),
        sa.Column("before_accepting", JSONB(), nullable=True),
        sa.Column("plates_planned", sa.Integer(), nullable=False),
        sa.Column("plates_total", sa.Integer(), nullable=False),
        sa.Column("reserved_g", sa.Numeric(precision=12, scale=3), nullable=False),
        sa.Column("print_s", sa.Integer(), nullable=True),
        sa.Column("swap_s", sa.Integer(), nullable=True),
        sa.Column("waiting_s", sa.Integer(), nullable=True),
        sa.Column("visits", sa.Integer(), nullable=True),
        sa.Column("night_ends", sa.Integer(), nullable=True),
        sa.Column("spool_loads", sa.Integer(), nullable=True),
        sa.Column("last_print_ends_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("off_bed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("fastest_ends_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("fastest_visits", sa.Integer(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "(state IN ('proposal', 'accepted')) = (closed_at IS NULL)",
            name=op.f("ck_planner_plans_closed_has_a_time"),
        ),
        sa.CheckConstraint(
            "CASE state WHEN 'proposal' THEN number IS NULL WHEN 'turned_down' THEN number IS NULL WHEN 'replaced' THEN true ELSE number IS NOT NULL END",
            name=op.f("ck_planner_plans_accepted_has_a_number"),
        ),
        sa.CheckConstraint(
            "state IN ('proposal', 'accepted', 'turned_down', 'replaced', 'undone', 'finished', 'removed')",
            name=op.f("ck_planner_plans_state_known"),
        ),
        sa.CheckConstraint(
            "(number IS NULL) = (accepted_at IS NULL)",
            name=op.f("ck_planner_plans_accepted_has_a_time"),
        ),
        sa.CheckConstraint("number >= 1", name=op.f("ck_planner_plans_counted_from_one")),
        sa.ForeignKeyConstraint(
            ["calculation_id"],
            ["planner_calculations.id"],
            name=op.f("fk_planner_plans_calculation_id"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["previous_plan_id"],
            ["planner_plans.id"],
            name=op.f("fk_planner_plans_previous_plan_id"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_planner_plans")),
        sa.UniqueConstraint("number", name=op.f("uq_planner_plans_number")),
    )
    op.create_index(
        "uq_planner_plans_accepted",
        "planner_plans",
        ["state"],
        unique=True,
        postgresql_where=sa.text("state = 'accepted'"),
    )
    op.create_index(
        "uq_planner_plans_proposal",
        "planner_plans",
        ["state"],
        unique=True,
        postgresql_where=sa.text("state = 'proposal'"),
    )
    op.create_table(
        "planner_project_revisions",
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("revision_id", sa.Uuid(), nullable=False),
        sa.Column("counts", sa.Boolean(), nullable=True),
        sa.Column("may_be_printed", sa.Boolean(), nullable=False),
        sa.Column("uses_printed_before", sa.Boolean(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["planner_projects.id"],
            name=op.f("fk_planner_project_revisions_project_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_planner_project_revisions")),
        sa.UniqueConstraint(
            "project_id",
            "revision_id",
            name=op.f("uq_planner_project_revisions_project_id_revision_id"),
        ),
    )
    op.create_table(
        "planner_approvals",
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("channel", sa.Integer(), nullable=False),
        sa.Column("material", sa.String(), nullable=True),
        sa.Column("colour_name", sa.String(), nullable=True),
        sa.Column("estimate_id", sa.Uuid(), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "material IS NOT NULL OR colour_name IS NOT NULL",
            name=op.f("ck_planner_approvals_names_a_filament"),
        ),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["planner_runs.id"],
            name=op.f("fk_planner_approvals_run_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_planner_approvals")),
        sa.UniqueConstraint("run_id", "channel", name=op.f("uq_planner_approvals_run_id_channel")),
    )
    op.create_table(
        "planner_fit_answers",
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("part_id", sa.Uuid(), nullable=False),
        sa.Column("revision_id", sa.Uuid(), nullable=False),
        sa.Column("answer", sa.String(12), nullable=False),
        sa.Column("reason", sa.String(30), nullable=True),
        sa.Column("note", sa.String(), nullable=True),
        sa.Column("photo_id", sa.Uuid(), nullable=True),
        sa.Column("new_version_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "answer IN ('fits', 'does_not_fit', 'not_sure')",
            name=op.f("ck_planner_fit_answers_answer_known"),
        ),
        sa.CheckConstraint(
            "reason IS NULL OR answer = 'does_not_fit'",
            name=op.f("ck_planner_fit_answers_reason_without_fit"),
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["planner_projects.id"],
            name=op.f("fk_planner_fit_answers_project_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["planner_runs.id"],
            name=op.f("fk_planner_fit_answers_run_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_planner_fit_answers")),
        sa.UniqueConstraint(
            "run_id", "part_id", name=op.f("uq_planner_fit_answers_run_id_part_id")
        ),
    )
    op.create_index(
        op.f("ix_planner_fit_answers_project_id"),
        "planner_fit_answers",
        ["project_id"],
        unique=False,
    )
    op.create_table(
        "planner_plan_runs",
        sa.Column("plan_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("plate_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=True),
        sa.Column("copy_number", sa.Integer(), nullable=False),
        sa.Column("try_number", sa.Integer(), nullable=False),
        sa.Column("is_demo", sa.Boolean(), nullable=False),
        sa.Column("place", sa.Integer(), nullable=True),
        sa.Column("had_started", sa.Boolean(), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("off_bed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("estimate_id", sa.Uuid(), nullable=True),
        sa.Column("estimate_state", sa.String(20), nullable=True),
        sa.Column("is_placeholder", sa.Boolean(), nullable=False),
        sa.Column("duration_s", sa.Integer(), nullable=True),
        sa.Column("left_out_by", sa.String(7), nullable=True),
        sa.Column("left_out_reason", sa.String(24), nullable=True),
        sa.Column("left_out_facts", JSONB(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "coalesce(left_out_by = 'planner', false) = (left_out_reason IS NOT NULL)",
            name=op.f("ck_planner_plan_runs_planner_has_a_reason"),
        ),
        sa.CheckConstraint(
            "left_out_by IN ('owner', 'planner')",
            name=op.f("ck_planner_plan_runs_left_out_by_known"),
        ),
        sa.CheckConstraint(
            "(place IS NULL) = (left_out_by IS NOT NULL)",
            name=op.f("ck_planner_plan_runs_has_a_place_or_not"),
        ),
        sa.CheckConstraint("place >= 1", name=op.f("ck_planner_plan_runs_counted_from_one")),
        sa.ForeignKeyConstraint(
            ["plan_id"],
            ["planner_plans.id"],
            name=op.f("fk_planner_plan_runs_plan_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_planner_plan_runs")),
        sa.UniqueConstraint("plan_id", "place", name=op.f("uq_planner_plan_runs_plan_id_place")),
        sa.UniqueConstraint("plan_id", "run_id", name=op.f("uq_planner_plan_runs_plan_id_run_id")),
    )
    op.create_index(
        op.f("ix_planner_plan_runs_run_id"), "planner_plan_runs", ["run_id"], unique=False
    )
    op.create_table(
        "planner_plate_links",
        sa.Column("before_id", sa.Uuid(), nullable=False),
        sa.Column("after_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(5), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "kind IN ('order', 'fit')", name=op.f("ck_planner_plate_links_kind_known")
        ),
        sa.CheckConstraint("before_id <> after_id", name=op.f("ck_planner_plate_links_two_plates")),
        sa.ForeignKeyConstraint(
            ["after_id"],
            ["planner_project_plates.id"],
            name=op.f("fk_planner_plate_links_after_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["before_id"],
            ["planner_project_plates.id"],
            name=op.f("fk_planner_plate_links_before_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_planner_plate_links")),
        sa.UniqueConstraint(
            "before_id",
            "after_id",
            "kind",
            name=op.f("uq_planner_plate_links_before_id_after_id_kind"),
        ),
    )
    op.create_index(
        op.f("ix_planner_plate_links_after_id"), "planner_plate_links", ["after_id"], unique=False
    )
    op.create_table(
        "planner_visit_answers",
        sa.Column("plan_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("planned_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("answer", sa.String(11), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "answer IN ('started', 'not_started', 'seen')",
            name=op.f("ck_planner_visit_answers_answer_known"),
        ),
        sa.ForeignKeyConstraint(
            ["plan_id"],
            ["planner_plans.id"],
            name=op.f("fk_planner_visit_answers_plan_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["planner_runs.id"],
            name=op.f("fk_planner_visit_answers_run_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_planner_visit_answers")),
        sa.UniqueConstraint(
            "plan_id",
            "run_id",
            "planned_at",
            name=op.f("uq_planner_visit_answers_plan_id_run_id_planned_at"),
        ),
    )
    op.create_table(
        "planner_plan_lines",
        sa.Column("plan_run_id", sa.Uuid(), nullable=False),
        sa.Column("channel", sa.Integer(), nullable=False),
        sa.Column("spool_id", sa.Uuid(), nullable=True),
        sa.Column("slot", sa.Integer(), nullable=True),
        sa.Column("takes_out_spool_id", sa.Uuid(), nullable=True),
        sa.Column("estimate_g", sa.Numeric(precision=12, scale=3), nullable=True),
        sa.Column("reserved_g", sa.Numeric(precision=12, scale=3), nullable=True),
        sa.Column("waste_missing", sa.Boolean(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "estimate_g >= 0", name=op.f("ck_planner_plan_lines_estimate_not_negative")
        ),
        sa.CheckConstraint(
            "reserved_g >= 0", name=op.f("ck_planner_plan_lines_reserve_not_negative")
        ),
        sa.CheckConstraint(
            "reserved_g IS NULL OR spool_id IS NOT NULL",
            name=op.f("ck_planner_plan_lines_held_on_a_spool"),
        ),
        sa.ForeignKeyConstraint(
            ["plan_run_id"],
            ["planner_plan_runs.id"],
            name=op.f("fk_planner_plan_lines_plan_run_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_planner_plan_lines")),
        sa.UniqueConstraint(
            "plan_run_id", "channel", name=op.f("uq_planner_plan_lines_plan_run_id_channel")
        ),
    )


def downgrade() -> None:
    op.drop_table("planner_plan_lines")
    op.drop_table("planner_visit_answers")
    op.drop_table("planner_plate_links")
    op.drop_table("planner_plan_runs")
    op.drop_table("planner_fit_answers")
    op.drop_table("planner_approvals")
    op.drop_table("planner_project_revisions")
    op.drop_table("planner_plans")
    op.drop_table("planner_pieces")
    op.drop_table("planner_draft_changes")
    op.drop_table("planner_seen_notes")
    op.drop_table("planner_reminders")
    op.drop_table("planner_draft")
    op.drop_table("planner_calculations")
    op.drop_table("planner_runs")
    op.drop_table("planner_project_plates")
    op.drop_table("planner_project_parts")
    op.drop_table("planner_projects")
    op.drop_table("planner_dates")
    op.drop_table("planner_settings")

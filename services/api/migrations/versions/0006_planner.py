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


def downgrade() -> None:
    op.drop_table("planner_runs")
    op.drop_table("planner_project_plates")
    op.drop_table("planner_project_parts")
    op.drop_table("planner_projects")
    op.drop_table("planner_dates")
    op.drop_table("planner_settings")

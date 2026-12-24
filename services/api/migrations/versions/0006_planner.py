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
        sa.Column("hours_owner", sa.String(10), nullable=True),
        sa.Column("sleep_from", sa.String(5), nullable=False),
        sa.Column("sleep_until", sa.String(5), nullable=False),
        sa.Column("prints_may_run_overnight", sa.Boolean(), nullable=False),
        sa.Column("avoid_night_ends", sa.Boolean(), nullable=False),
        sa.Column("fewer_loads", sa.Boolean(), nullable=False),
        sa.Column("avoid_leftovers", sa.Boolean(), nullable=False),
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
        sa.CheckConstraint(
            "hours_owner IN ('owner', 'demo')",
            name=op.f("ck_planner_settings_hours_owner_known"),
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


def downgrade() -> None:
    op.drop_table("planner_dates")
    op.drop_table("planner_settings")

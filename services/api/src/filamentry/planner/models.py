"""Tables owned by the planner module. No other module reads or writes them."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, Numeric, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from filamentry.core.database import Base, CreatedMixin, IdMixin, TimestampMixin, VersionMixin

# "HH:MM"; an end may be "24:00".
_CLOCK_TIME = String(5)
# The spare has one decimal, up to 50.
_ONE_DECIMAL = Numeric(4, 1)

SETTINGS_ID = 1


class SettingsRow(TimestampMixin, VersionMixin, Base):
    """The one record of hours, planning and spare filament.

    "Call a weighing old after" is edited with it but belongs to ``spools``.
    """

    __tablename__ = "planner_settings"
    __table_args__ = (
        CheckConstraint(f"id = {SETTINGS_ID}", name="only_one"),
        CheckConstraint("finish_later_s BETWEEN 0 AND 14400", name="finish_later_in_range"),
        CheckConstraint("swap_time_s BETWEEN 0 AND 7200", name="swap_time_in_range"),
        CheckConstraint("extra_percent BETWEEN 0 AND 50", name="extra_percent_in_range"),
        CheckConstraint("extra_g BETWEEN 0 AND 50", name="extra_g_in_range"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)

    # Lists of {"start", "end"}. NULL: never set.
    weekday_hours: Mapped[list[dict[str, str]] | None] = mapped_column(JSONB(none_as_null=True))
    weekend_hours: Mapped[list[dict[str, str]] | None] = mapped_column(JSONB(none_as_null=True))
    # Per group of hours, also the sleep hours: "owner" or "sample:<removals at loading>". A group
    # nobody set is left out. Undo needs it per group (see ``preferences.sample_source``).
    hour_sources: Mapped[dict[str, str]] = mapped_column(JSONB, default=dict)
    sleep_from: Mapped[str] = mapped_column(_CLOCK_TIME, default="23:00")
    sleep_until: Mapped[str] = mapped_column(_CLOCK_TIME, default="07:00")

    # ASSUMPTION(planning-defaults): the switches start as the approved boards draw them.
    prints_may_run_overnight: Mapped[bool] = mapped_column(default=True)
    avoid_night_ends: Mapped[bool] = mapped_column(default=False)
    fewer_loads: Mapped[bool] = mapped_column(default=True)
    avoid_leftovers: Mapped[bool] = mapped_column(default=True)
    # The version of this record in which the owner switched "Avoid small leftovers" on. NULL: it
    # is off, or on without the owner ever switching it on. A version and not a time, because a
    # plan can be on the clock of a recording (see ``preferences.leftovers_go_first``).
    avoid_leftovers_since_version: Mapped[int | None]

    finish_later_s: Mapped[int] = mapped_column(default=30 * 60)
    swap_time_s: Mapped[int] = mapped_column(default=15 * 60)
    extra_percent: Mapped[Decimal] = mapped_column(_ONE_DECIMAL, default=Decimal(8))
    extra_g: Mapped[Decimal] = mapped_column(_ONE_DECIMAL, default=Decimal(3))

    # How often the demo data was removed: undo never brings back sample hours from before that.
    # Counted outside the version (``preferences.count_removal``).
    sample_removals: Mapped[int] = mapped_column(default=0)
    # "owner", or "app" when the demo data changed the record.
    updated_by: Mapped[str | None] = mapped_column(String(10))


class DateRow(IdMixin, TimestampMixin, VersionMixin, Base):
    """Days when the owner is away, or home at other times."""

    __tablename__ = "planner_dates"
    __table_args__ = (
        CheckConstraint("kind IN ('away', 'home')", name="kind_known"),
        CheckConstraint("last_day >= first_day", name="ends_after_start"),
    )

    kind: Mapped[str] = mapped_column(String(4))
    first_day: Mapped[date]
    from_time: Mapped[str] = mapped_column(_CLOCK_TIME)
    last_day: Mapped[date]
    until_time: Mapped[str] = mapped_column(_CLOCK_TIME)
    is_demo: Mapped[bool] = mapped_column(default=False)


# --- The planning list ----------------------------------------------------------------------------
#
# Nothing here says what is free, how far a project is or when something prints: that is worked out
# at every read. Models, parts, revisions, plates and spools belong to other modules, so they are
# plain IDs.


class ProjectRow(IdMixin, TimestampMixin, VersionMixin, Base):
    """One model the owner wants to build.

    Several open ones of one model are possible (D10, "Build another one"), so nothing unique
    guards that. Whoever adds to an open one locks the model first.
    """

    __tablename__ = "planner_projects"
    __table_args__ = (
        CheckConstraint("state IN ('open', 'stopped', 'finished')", name="state_known"),
        CheckConstraint("sets >= 1", name="at_least_one_set"),
        CheckConstraint("when_late IN ('plan_anyway', 'do_not_plan')", name="when_late_known"),
    )

    model_id: Mapped[UUID] = mapped_column(index=True)
    # How many finished models are wanted: only whole sets of the project's plates count.
    sets: Mapped[int]
    state: Mapped[str] = mapped_column(String(10), default="open")
    stopped_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]

    deadline_at: Mapped[datetime | None]
    # What to do when the deadline can't be met. NULL without a deadline.
    when_late: Mapped[str | None] = mapped_column(String(12))


class ProjectPartRow(IdMixin, Base):
    """The project's own copy of a part: a later change of the model doesn't change it silently."""

    __tablename__ = "planner_project_parts"
    __table_args__ = (
        UniqueConstraint("project_id", "part_id"),
        CheckConstraint("needed >= 1", name="at_least_one_needed"),
    )

    project_id: Mapped[UUID] = mapped_column(ForeignKey("planner_projects.id", ondelete="CASCADE"))
    part_id: Mapped[UUID]
    revision_id: Mapped[UUID]
    # Pieces for one finished model.
    needed: Mapped[int]
    kind: Mapped[str] = mapped_column(String(10))
    is_included: Mapped[bool] = mapped_column(default=True)
    # Lists of {"material", "colour_name"}. NULL: the part has no such list, so any may be offered.
    accepted_filaments: Mapped[list[dict[str, Any]] | None] = mapped_column(
        JSONB(none_as_null=True)
    )
    # Parts with the same name here get the same filament. NULL: in no group.
    matching_group: Mapped[str | None] = mapped_column(String(120))


class ProjectPlateRow(IdMixin, Base):
    """A plate of a project, and how the owner wants it printed."""

    __tablename__ = "planner_project_plates"
    __table_args__ = (
        UniqueConstraint("project_id", "plate_id"),
        CheckConstraint("copies BETWEEN 1 AND 99", name="copies_in_range"),
        CheckConstraint("overnight IN ('as_rules', 'always', 'never')", name="overnight_known"),
    )

    project_id: Mapped[UUID] = mapped_column(ForeignKey("planner_projects.id", ondelete="CASCADE"))
    plate_id: Mapped[UUID]
    # In total, printed ones included.
    copies: Mapped[int]
    is_optional: Mapped[bool] = mapped_column(default=False)
    position: Mapped[int]
    overnight: Mapped[str] = mapped_column(String(8), default="as_rules")
    # The must rule per colour (K26.10): the same brand, family or finish, or always one spool.
    # NULL: any spool of the plate's own filament.
    filament_rules: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB(none_as_null=True))
    is_removed: Mapped[bool] = mapped_column(default=False)


class RunRow(IdMixin, CreatedMixin, Base):
    """A planned print: one plate, one copy, one try.

    Its ID stays the same from plan to plan, because reservations and prints refer to it.
    """

    __tablename__ = "planner_runs"
    __table_args__ = (
        UniqueConstraint("project_id", "plate_id", "copy_number", "try_number"),
        CheckConstraint("copy_number >= 1 AND try_number >= 1", name="counted_from_one"),
    )

    # NULL: "Just print it", for no project.
    project_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("planner_projects.id", ondelete="CASCADE")
    )
    plate_id: Mapped[UUID]
    copy_number: Mapped[int]
    try_number: Mapped[int] = mapped_column(default=1)
    retry_of_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("planner_runs.id", ondelete="CASCADE")
    )
    # Set when it is made and never changed: a sample print uses sample spools (D0).
    is_demo: Mapped[bool]
    is_left_out: Mapped[bool] = mapped_column(default=False)
    # What the owner chose with "Add to plan", as ``PlannedSpool`` in JSON. It is a wish for this
    # print, not a must rule; nothing is reserved.
    chosen_spools: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)


class QueueRow(IdMixin, TimestampMixin, VersionMixin, Base):
    """One intention. When it has a project, that project uses the very same UUID."""

    __tablename__ = "planner_queue"
    __table_args__ = (CheckConstraint("sets >= 1", name="positive_sets"),)

    model_id: Mapped[UUID] = mapped_column(index=True)
    part_id: Mapped[UUID | None]
    revision_id: Mapped[UUID | None]
    plate_id: Mapped[UUID | None]
    dismissed_retries: Mapped[list[str] | None] = mapped_column(JSONB(none_as_null=True))
    plate_ids: Mapped[list[str] | None] = mapped_column(JSONB(none_as_null=True))
    # The requested total can exceed the executable quantity on the project.
    sets: Mapped[int] = mapped_column(BigInteger)
    promoted_at: Mapped[datetime | None]
    skipped: Mapped[bool] = mapped_column(default=False)
    removed: Mapped[bool] = mapped_column(default=False)
    # Included part -> pinned revision. Null waits for the first revision.
    revisions: Mapped[dict[str, str | None]] = mapped_column(JSONB, default=dict)
    missing: Mapped[list[str]] = mapped_column(JSONB, default=list)
    reason: Mapped[str | None]

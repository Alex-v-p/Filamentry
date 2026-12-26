"""Tables owned by the planner module. No other module reads or writes them."""

from datetime import date
from decimal import Decimal

from sqlalchemy import CheckConstraint, Numeric, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from filamentry.core.database import Base, IdMixin, TimestampMixin, VersionMixin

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

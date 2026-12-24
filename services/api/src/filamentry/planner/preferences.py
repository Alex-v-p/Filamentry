"""The one record of hours, dates, planning and filament values, and its rules.

Every writer locks the settings row first, so hours and dates are always checked against each
other as they are stored. Services never commit.
"""

import re
from collections.abc import Sequence
from dataclasses import asdict, dataclass, fields, replace
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from filamentry.activity import service as activity
from filamentry.activity.contracts import (
    CHANGED_SINCE,
    ActivityEvent,
    Actor,
    ActorType,
    UndoRule,
)
from filamentry.activity.sentences import change
from filamentry.core.clock import local_timezone
from filamentry.core.errors import (
    ChangedElsewhereError,
    FieldProblem,
    InvalidInputError,
    NotFoundError,
)
from filamentry.core.quantities import format_decimal
from filamentry.planner import history_text
from filamentry.planner.contracts import (
    DateKind,
    DateValues,
    HourLine,
    HoursOwner,
    PlannerDate,
    PlannerSettings,
    PlannerValues,
)
from filamentry.planner.models import SETTINGS_ID, DateRow, SettingsRow
from filamentry.printer import service as printer
from filamentry.spools import service as spools

HOUR_FIELDS = (*history_text.SWAP_HOURS, history_text.SLEEP_HOURS)
VALUE_FIELDS = tuple(field.name for field in fields(PlannerValues))
SETTINGS_TARGET = "planner_settings"
DATE_TARGET = "planner_date"

_MOST_LINES = 4
_LONGEST_SLEEP_MIN = 16 * 60
_DAY_MIN = 24 * 60
_WEEK_MIN = 7 * _DAY_MIN
_CLOCK_TIME = re.compile(r"([01]\d|2[0-3]):[0-5]\d|24:00")

# Lowest and highest, both allowed. Seconds are whole minutes.
_RANGES = {
    "finish_later_s": (0, 240 * 60),
    "swap_time_s": (0, 120 * 60),
    "extra_percent": (0, 50),
    "extra_g": (0, 50),
    "weigh_old_after_days": (1, 365),
}


def setting_value_name(field: str) -> str:
    """The name of this value for the undo rule of the history."""
    return f"planner.setting:{field}"


def date_value_name(date_id: UUID) -> str:
    return f"planner.date:{date_id}"


# --- Reading --------------------------------------------------------------------------------------


def today(session: Session) -> date:
    """The day on the planner's clock, which is the recording's while that is the source."""
    return printer.source_state(session).now.astimezone(local_timezone()).date()


def get_preferences(session: Session) -> PlannerSettings:
    row = session.get(SettingsRow, SETTINGS_ID, populate_existing=True)

    return settings_of(session, row)


def lock_settings(session: Session) -> SettingsRow:
    """The row, made with its defaults when missing, and locked until the transaction ends."""
    session.execute(insert(SettingsRow).values(id=SETTINGS_ID).on_conflict_do_nothing())

    return session.scalars(
        select(SettingsRow).with_for_update().execution_options(populate_existing=True)
    ).one()


def settings_of(session: Session, row: SettingsRow | None) -> PlannerSettings:
    """Without a row: the defaults."""
    old_after_days = spools.get_preferences(session).weight_old_after_days
    is_saved = row is not None

    if row is None:
        # Not added to the session: only its column defaults are wanted.
        row = SettingsRow(**_column_defaults())

    return PlannerSettings(
        weekday_hours=read_lines(row.weekday_hours),
        weekend_hours=read_lines(row.weekend_hours),
        sleep_hours=HourLine(row.sleep_from, row.sleep_until),
        prints_may_run_overnight=row.prints_may_run_overnight,
        avoid_night_ends=row.avoid_night_ends,
        fewer_loads=row.fewer_loads,
        avoid_leftovers=row.avoid_leftovers,
        finish_later_s=row.finish_later_s,
        swap_time_s=row.swap_time_s,
        extra_percent=row.extra_percent,
        extra_g=row.extra_g,
        weigh_old_after_days=old_after_days,
        version=row.version if is_saved else 1,
        hours_owner=HoursOwner(row.hours_owner) if row.hours_owner else None,
        updated_at=row.updated_at if is_saved and row.updated_by else None,
        updated_by=ActorType(row.updated_by) if row.updated_by else None,
    )


def _column_defaults() -> dict[str, Any]:
    return {
        column.name: column.default.arg
        for column in SettingsRow.__table__.columns
        if column.default is not None and column.default.is_scalar
    }


def read_lines(stored: list[dict[str, str]] | None) -> tuple[HourLine, ...] | None:
    return None if stored is None else tuple(HourLine(**line) for line in stored)


def stored_value(value: Any) -> Any:
    """A setting as JSON, as the history keeps it."""
    if isinstance(value, HourLine):
        return asdict(value)

    if isinstance(value, tuple):
        return [asdict(line) for line in value]

    if isinstance(value, Decimal):
        return format_decimal(value)

    return value


def read_value(field: str, stored: Any) -> Any:
    if field == history_text.SLEEP_HOURS:
        return HourLine(**stored)

    if field in history_text.SWAP_HOURS:
        return read_lines(stored)

    if field in ("extra_percent", "extra_g"):
        return Decimal(stored)

    return stored


def normalised(values: PlannerValues) -> PlannerValues:
    """Once any swap hours exist, the whole week is set: the other days have none, not unknown."""
    if not values.weekday_hours and not values.weekend_hours:
        return replace(values, weekday_hours=None, weekend_hours=None)

    return replace(
        values,
        weekday_hours=values.weekday_hours or (),
        weekend_hours=values.weekend_hours or (),
    )


# --- Saving the settings --------------------------------------------------------------------------


def save_preferences(
    session: Session, actor: Actor, wanted: PlannerValues, *, version: int
) -> UUID | None:
    """One save, one history entry. None when nothing differs.

    ``version`` is the one that was read: an older one is refused with the present values.
    """
    row = lock_settings(session)
    current = settings_of(session, row)

    if version != row.version:
        raise _changed_elsewhere(current)

    wanted = normalised(wanted)
    check_values(session, wanted, before=current)
    changed = [f for f in VALUE_FIELDS if getattr(wanted, f) != getattr(current, f)]

    if not changed:
        return None

    changes_hours = any(field in HOUR_FIELDS for field in changed)
    owner = HoursOwner.OWNER if changes_hours else current.hours_owner
    write_values(session, row, actor, wanted, owner)

    # A group without hours that becomes "set, none" reads the same, so it gets no line.
    visible = [
        field
        for field in changed
        if not (field in history_text.SWAP_HOURS and not getattr(current, field))
        or getattr(wanted, field)
    ]
    names = [setting_value_name(field) for field in changed]

    return activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="settings.changed",
            target_type=SETTINGS_TARGET,
            target_id=None,
            sentence=history_text.settings_sentence(wanted, visible),
            detail=history_text.settings_detail(current, wanted, visible),
            changes={
                field: change(
                    stored_value(getattr(current, field)),
                    stored_value(getattr(wanted, field)),
                    history_text.unit_of(field),
                )
                for field in changed
            },
            facts={
                "before": {f: stored_value(getattr(current, f)) for f in changed},
                "after": {f: stored_value(getattr(wanted, f)) for f in changed},
                "hours_before": {f: stored_value(getattr(current, f)) for f in HOUR_FIELDS},
                "owner_before": current.hours_owner,
                "removals": row.sample_removals,
            },
            undo=UndoRule(possible=True, depends_on=tuple(names)),
            ends_undo=dict.fromkeys(names, CHANGED_SINCE),
        ),
    )


def write_values(
    session: Session,
    row: SettingsRow,
    actor: Actor,
    values: PlannerValues,
    owner: HoursOwner | None,
) -> None:
    """Stores checked values in the locked row, and the weighing age with the spools."""
    preferences = spools.get_preferences(session)

    if preferences.weight_old_after_days != values.weigh_old_after_days:
        wanted = replace(preferences, weight_old_after_days=values.weigh_old_after_days)
        spools.update_preferences(session, actor, wanted)

    row.weekday_hours = stored_value(values.weekday_hours)
    row.weekend_hours = stored_value(values.weekend_hours)
    row.sleep_from = values.sleep_hours.start
    row.sleep_until = values.sleep_hours.end
    row.prints_may_run_overnight = values.prints_may_run_overnight
    row.avoid_night_ends = values.avoid_night_ends
    row.fewer_loads = values.fewer_loads
    row.avoid_leftovers = values.avoid_leftovers
    row.finish_later_s = values.finish_later_s
    row.swap_time_s = values.swap_time_s
    row.extra_percent = values.extra_percent
    row.extra_g = values.extra_g
    row.hours_owner = owner
    row.updated_by = actor.type
    # Also when only the weighing age changed, so that another device notices the new version.
    flag_modified(row, "updated_by")
    session.flush()


def _changed_elsewhere(current: PlannerSettings) -> ChangedElsewhereError:
    error = ChangedElsewhereError(current.version)
    error.context.update(
        changed_by=current.updated_by,
        changed_at=current.updated_at.isoformat() if current.updated_at else None,
        current={f: stored_value(getattr(current, f)) for f in VALUE_FIELDS},
    )

    return error


# --- The rules ------------------------------------------------------------------------------------


def refusal(code: str, detail: str, field: str, **context: Any) -> InvalidInputError:
    """The page has the words: it goes by the code and the field."""
    return InvalidInputError(
        detail, code=code, errors=[FieldProblem(field=field, message=code)], context=context
    )


def minutes(clock_time: str) -> int:
    hours, rest = clock_time.split(":")

    return int(hours) * 60 + int(rest)


def span(start: str, end: str) -> tuple[int, int]:
    """Minutes from midnight of the day it starts on."""
    first = minutes(start)
    last = minutes(end)

    return first, last if last > first else last + _DAY_MIN


def check_line(start: str, end: str, field: str) -> None:
    for clock_time in (start, end):
        if not _CLOCK_TIME.fullmatch(clock_time):
            raise refusal("invalid_time", "Enter a time such as 07:00.", field)

    if start == "24:00":
        raise refusal("start_at_24", "Use 00:00 to 23:59.", field)

    if start == end:
        raise refusal("same_start_and_end", "Start and end are the same.", field)


def check_values(session: Session, values: PlannerValues, *, before: PlannerValues | None) -> None:
    """``before`` None: putting back an earlier record, which may have had no hours."""
    for field, (lowest, highest) in _RANGES.items():
        value = getattr(values, field)
        is_whole_minutes = not field.endswith("_s") or value % 60 == 0
        has_one_decimal = not isinstance(value, Decimal) or value == round(value, 1)

        if not (lowest <= value <= highest and is_whole_minutes and has_one_decimal):
            raise refusal(
                "out_of_range",
                "This value is not allowed.",
                field,
                lowest=lowest,
                highest=highest,
            )

    sleep = values.sleep_hours
    check_line(sleep.start, sleep.end, history_text.SLEEP_HOURS)
    sleep_start, sleep_end = span(sleep.start, sleep.end)

    if sleep_end - sleep_start > _LONGEST_SLEEP_MIN:
        raise refusal("sleep_too_long", "Sleep at most 16 hours.", history_text.SLEEP_HOURS)

    for field in history_text.SWAP_HOURS:
        lines = getattr(values, field) or ()

        if len(lines) > _MOST_LINES:
            raise refusal("too_many_lines", "Use at most 4 lines.", field)

        for index, line in enumerate(lines):
            check_line(line.start, line.end, f"{field}.{index}")

    had_hours = before is not None and (before.weekday_hours or before.weekend_hours)

    if had_hours and not (values.weekday_hours or values.weekend_hours):
        raise refusal(
            "last_hours_removed",
            "Keep at least one time in the week, or no plan is possible.",
            "weekday_hours",
        )

    week = _week(values)
    _check_overlaps(week)

    sleep_changed = before is not None and before.sleep_hours != sleep

    for line in week:
        _check_awake(sleep, line, sleep_changed)

    # An undo may bring back other sleep hours too, so it is checked as well.
    if before is None or sleep_changed:
        for dates in current_dates(session):
            if dates.kind is DateKind.HOME:
                _check_home_hours(sleep, dates, "sleep_over_dates", history_text.SLEEP_HOURS)


@dataclass(frozen=True)
class _WeekLine:
    field: str
    day: int  # 0 is Monday
    line: HourLine
    start: int  # minutes from Monday 00:00
    end: int


def _week(values: PlannerValues) -> list[_WeekLine]:
    week = []

    for day in range(7):
        field = history_text.SWAP_HOURS[0 if day < 5 else 1]

        for index, line in enumerate(getattr(values, field) or ()):
            start, end = span(line.start, line.end)
            offset = day * _DAY_MIN
            week.append(_WeekLine(f"{field}.{index}", day, line, offset + start, offset + end))

    return week


def _check_overlaps(week: Sequence[_WeekLine]) -> None:
    """Per real night: past midnight meets the next day's lines, and Sunday meets Monday."""
    for number, first in enumerate(week):
        for second in week[number + 1 :]:
            for shift in (-_WEEK_MIN, 0, _WEEK_MIN):
                if first.start < second.end + shift and second.start + shift < first.end:
                    raise refusal(
                        "hours_overlap",
                        "These hours overlap.",
                        second.field,
                        other=first.field,
                        day=second.day,
                    )


def _asleep_at(sleep: HourLine, start: int, end: int) -> str | None:
    """Which end of the hours lies in a night, or None when they don't meet one."""
    sleep_start, sleep_end = span(sleep.start, sleep.end)

    for day in range(start // _DAY_MIN - 1, end // _DAY_MIN + 1):
        night_start = day * _DAY_MIN + sleep_start
        night_end = day * _DAY_MIN + sleep_end

        if start < night_end and night_start < end:
            return "asleep_at_start" if night_start <= start else "asleep_at_end"

    return None


def _check_awake(sleep: HourLine, line: _WeekLine, sleep_changed: bool) -> None:
    code = _asleep_at(sleep, line.start, line.end)

    if code is None:
        return

    context = {"line": line.field, "start": line.line.start, "end": line.line.end, "day": line.day}

    if sleep_changed:
        raise refusal(
            "sleep_over_hours",
            "You have hours in this time.",
            history_text.SLEEP_HOURS,
            **context,
        )

    raise refusal(
        code,
        "These hours are in your sleep hours.",
        line.field,
        sleep_from=sleep.start,
        sleep_until=sleep.end,
        day=line.day,
    )


def _check_home_hours(sleep: HourLine, dates: DateValues, code: str, field: str) -> None:
    start, end = span(dates.from_time, dates.until_time)
    asleep_at = _asleep_at(sleep, start, end)

    if asleep_at is not None:
        raise refusal(
            code or asleep_at,
            "These hours are in your sleep hours.",
            field,
            sleep_from=sleep.start,
            sleep_until=sleep.end,
            first_day=dates.first_day.isoformat(),
        )


# --- Dates ----------------------------------------------------------------------------------------


def date_of(row: DateRow) -> PlannerDate:
    return PlannerDate(
        id=row.id,
        kind=DateKind(row.kind),
        first_day=row.first_day,
        from_time=row.from_time,
        last_day=row.last_day,
        until_time=row.until_time,
        is_demo=row.is_demo,
        version=row.version,
    )


def stored_date(dates: PlannerDate) -> dict[str, Any]:
    return {
        "kind": dates.kind.value,
        "first_day": dates.first_day.isoformat(),
        "from_time": dates.from_time,
        "last_day": dates.last_day.isoformat(),
        "until_time": dates.until_time,
        "is_demo": dates.is_demo,
    }


def current_dates(session: Session) -> list[PlannerDate]:
    """Without the past ones, sorted by start."""
    rows = session.scalars(
        select(DateRow)
        .where(DateRow.last_day >= today(session))
        .order_by(DateRow.first_day, DateRow.from_time, DateRow.id)
    )

    return [date_of(row) for row in rows]


def check_free_days(session: Session, wanted: DateValues, date_id: UUID | None) -> None:
    """Two sets of dates never share a day."""
    shares_a_day = [DateRow.first_day <= wanted.last_day, DateRow.last_day >= wanted.first_day]

    if date_id is not None:
        shares_a_day.append(DateRow.id != date_id)

    other = session.scalars(
        select(DateRow).where(*shares_a_day).order_by(DateRow.first_day).limit(1)
    ).first()

    if other is not None:
        raise refusal(
            "dates_overlap",
            "These dates overlap with other dates.",
            "first_day",
            first_day=other.first_day.isoformat(),
            last_day=other.last_day.isoformat(),
        )


def check_date_shape(sleep: HourLine, wanted: DateValues) -> None:
    """The rules that don't depend on what day it is."""
    if wanted.last_day < wanted.first_day:
        raise refusal("last_day_before_first", "End on or after the first day.", "last_day")

    if wanted.kind is DateKind.HOME:
        check_line(wanted.from_time, wanted.until_time, "until_time")
        _check_home_hours(sleep, wanted, "", "from_time")

        return

    for clock_time, field in ((wanted.from_time, "from_time"), (wanted.until_time, "until_time")):
        if not _CLOCK_TIME.fullmatch(clock_time):
            raise refusal("invalid_time", "Enter a time such as 07:00.", field)

    if wanted.from_time == "24:00":
        raise refusal("start_at_24", "Use 00:00 to 23:59.", "from_time")

    starts = (wanted.first_day.toordinal(), minutes(wanted.from_time))
    ends = (wanted.last_day.toordinal(), minutes(wanted.until_time))

    if ends <= starts:
        raise refusal("ends_before_start", "End after the start.", "until_time")


def write_date(row: DateRow, wanted: DateValues, *, is_demo: bool) -> None:
    row.kind = wanted.kind.value
    row.first_day = wanted.first_day
    row.from_time = wanted.from_time
    row.last_day = wanted.last_day
    row.until_time = wanted.until_time
    row.is_demo = is_demo


def date_row(session: Session, date_id: UUID) -> DateRow:
    row = session.get(DateRow, date_id, populate_existing=True)

    if row is None:
        raise NotFoundError("These dates no longer exist.")

    return row

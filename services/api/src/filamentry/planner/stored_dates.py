"""The stored days away and days at home at other times, and the planner's clock.

Every writer locks the settings row first (``preferences.lock_settings``).
"""

from datetime import date, datetime, time
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.core.clock import local_timezone
from filamentry.core.errors import NotFoundError
from filamentry.planner.contracts import DateKind, DateValues, PlannerDate, PlannerValues
from filamentry.planner.models import DateRow
from filamentry.planner.setting_rules import check_dates, refusal
from filamentry.printer import service as printer

DATE_TARGET = "planner_date"


def date_value_name(date_id: UUID) -> str:
    """The name of these dates for the undo rule of the history."""
    return f"planner.date:{date_id}"


# --- The planner's clock --------------------------------------------------------------------------


def local_now(session: Session) -> datetime:
    """The planner's clock, which is the recording's while that is the source."""
    return printer.source_state(session).now.astimezone(local_timezone())


def today(session: Session) -> date:
    return local_now(session).date()


def has_started(session: Session, dates: DateValues) -> bool:
    """Dates are local times without a zone, so they are compared with the clock on the wall."""
    starts = datetime.combine(dates.first_day, time.fromisoformat(dates.from_time))

    return starts <= local_now(session).replace(tzinfo=None)


# --- Reading and writing --------------------------------------------------------------------------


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
    """Dates as JSON, as the history keeps them."""
    return {
        "kind": dates.kind.value,
        "first_day": dates.first_day.isoformat(),
        "from_time": dates.from_time,
        "last_day": dates.last_day.isoformat(),
        "until_time": dates.until_time,
        "is_demo": dates.is_demo,
    }


def read_date(stored: dict[str, Any]) -> DateValues:
    return DateValues(
        kind=DateKind(stored["kind"]),
        first_day=date.fromisoformat(stored["first_day"]),
        from_time=stored["from_time"],
        last_day=date.fromisoformat(stored["last_day"]),
        until_time=stored["until_time"],
    )


def date_row(session: Session, date_id: UUID) -> DateRow:
    row = session.get(DateRow, date_id, populate_existing=True)

    if row is None:
        raise NotFoundError("These dates no longer exist.")

    return row


def current_dates(session: Session) -> list[PlannerDate]:
    """Without the past ones, sorted by start."""
    rows = session.scalars(
        select(DateRow)
        .where(DateRow.last_day >= today(session))
        .order_by(DateRow.first_day, DateRow.from_time, DateRow.id)
    )

    return [date_of(row) for row in rows]


def write_date(row: DateRow, wanted: DateValues, *, is_demo: bool) -> None:
    row.kind = wanted.kind.value
    row.first_day = wanted.first_day
    row.from_time = wanted.from_time
    row.last_day = wanted.last_day
    row.until_time = wanted.until_time
    row.is_demo = is_demo


# --- Checking -------------------------------------------------------------------------------------


def check_fits(
    session: Session, settings: PlannerValues, wanted: DateValues, date_id: UUID | None
) -> None:
    """Everything except when they may start and end. ``date_id``: the dates being changed."""
    others = [other for other in current_dates(session) if other.id != date_id]
    check_dates(wanted, settings, others, today(session))
    _check_free_days(session, wanted, date_id)


def _check_free_days(session: Session, wanted: DateValues, date_id: UUID | None) -> None:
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
            kind=other.kind,
        )

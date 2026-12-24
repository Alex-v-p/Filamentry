"""The sample hours and dates of the demo data: loading them, counting them, taking them away.

No history entry: the demo module writes one for loading and removing as a whole.
"""

from dataclasses import replace
from datetime import date
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import APP
from filamentry.core.errors import InvalidInputError
from filamentry.planner import preferences
from filamentry.planner.contracts import (
    DateKind,
    DateValues,
    DemoHours,
    HourLine,
    HoursOwner,
    SampleHoursLoaded,
)
from filamentry.planner.models import SETTINGS_ID, DateRow, SettingsRow

SAMPLE_WEEKDAY_HOURS = (HourLine("07:00", "08:00"), HourLine("18:00", "23:00"))
SAMPLE_WEEKEND_HOURS = (HourLine("09:00", "23:00"),)

# Fixed IDs, so that loading twice adds nothing.
SAMPLE_DATES = {
    UUID("00000000-0000-7000-8000-0000000d9001"): DateValues(
        DateKind.AWAY, date(2026, 1, 24), "09:00", date(2026, 1, 25), "20:00"
    ),
    UUID("00000000-0000-7000-8000-0000000d9002"): DateValues(
        DateKind.HOME, date(2026, 1, 30), "08:00", date(2026, 1, 30), "23:00"
    ),
}


def load_sample_hours(session: Session) -> SampleHoursLoaded:
    """Never replaces hours the owner saved; sample dates that overlap other dates are left out."""
    row = preferences.lock_settings(session)
    keeps_own_hours = row.hours_owner == HoursOwner.OWNER

    if not keeps_own_hours and row.hours_owner != HoursOwner.DEMO:
        current = preferences.settings_of(session, row)
        sample = replace(
            current,
            weekday_hours=SAMPLE_WEEKDAY_HOURS,
            weekend_hours=SAMPLE_WEEKEND_HOURS,
        )
        preferences.write_values(session, row, APP, sample, HoursOwner.DEMO)

    skipped = 0

    for date_id, wanted in SAMPLE_DATES.items():
        if session.get(DateRow, date_id) is not None:
            continue

        try:
            preferences.check_date_shape(HourLine(row.sleep_from, row.sleep_until), wanted)
            preferences.check_free_days(session, wanted, None)
        except InvalidInputError:
            skipped += 1
            continue

        sample_row = DateRow(id=date_id)
        preferences.write_date(sample_row, wanted, is_demo=True)
        session.add(sample_row)
        session.flush()

    return SampleHoursLoaded(own_hours_kept=keeps_own_hours, dates_skipped=skipped)


def remove_sample_hours(session: Session) -> None:
    """Hours and dates the owner saved stay; sample hours become "not set" again."""
    row = preferences.lock_settings(session)
    row.sample_removals += 1

    if row.hours_owner == HoursOwner.DEMO:
        row.weekday_hours = None
        row.weekend_hours = None
        row.hours_owner = None
        row.updated_by = APP.type

    session.execute(delete(DateRow).where(DateRow.is_demo))
    session.flush()


def count_demo(session: Session) -> DemoHours:
    row = session.get(SettingsRow, SETTINGS_ID, populate_existing=True)
    owner = None if row is None else row.hours_owner
    dates = select(func.count()).select_from(DateRow).where(DateRow.is_demo)

    return DemoHours(
        has_sample_hours=owner == HoursOwner.DEMO,
        sample_dates=session.scalar(dates) or 0,
        has_own_hours=owner == HoursOwner.OWNER,
    )


def remove_demo(session: Session) -> None:
    remove_sample_hours(session)

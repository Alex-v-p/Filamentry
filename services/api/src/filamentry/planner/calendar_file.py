"""The calendar file with the visits of the accepted plan."""

from dataclasses import dataclass

from sqlalchemy.orm import Session

from filamentry.planner.not_built import not_built


@dataclass(frozen=True)
class CalendarFile:
    name: str
    text: str  # iCalendar, with times in UTC


def calendar_file(session: Session) -> CalendarFile:
    """One entry per visit. ConflictError ``no_accepted_plan`` without one."""
    not_built()

"""Reminders ("Remind me after Frame"): an alert once that print has ended."""

from datetime import datetime
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.planner.not_built import not_built
from filamentry.planner.schemas_follow import ReminderView


def add_reminder(
    session: Session,
    actor: Actor,
    attempt_id: UUID | None,
    spool_id: UUID,
    *,
    run_id: UUID | None = None,
) -> ReminderView:
    """About a planned print or an attempt, never both. The same one twice is one reminder, also
    when a planned print has started and is named by its attempt."""
    not_built()


def remove_reminder(session: Session, reminder_id: UUID) -> None:
    """Undo of setting one. Its alert goes too, if it has one. One that is gone stays gone."""
    not_built()


def follow_reminders(session: Session, at: datetime) -> None:
    """Raises those whose print has ended, and closes those whose spool was weighed after it or
    whose print is confirmed with its grams."""
    not_built()

"""Reminders ("Remind me after Frame"): an alert once that print has ended."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.core.clock import utc_now
from filamentry.core.errors import InvalidInputError, NotFoundError
from filamentry.core.ids import new_id
from filamentry.planner import plan_alerts
from filamentry.planner.follow.facts import read_plan_now
from filamentry.planner.plan_contracts import ReminderDone
from filamentry.planner.plan_models import ReminderRow
from filamentry.planner.schemas_follow import ReminderView
from filamentry.printer import service as printer
from filamentry.printer.contracts import PrintAnswers
from filamentry.spools import service as spools
from filamentry.spools.contracts import SpoolStock


def add_reminder(session: Session, actor: Actor, attempt_id: UUID, spool_id: UUID) -> ReminderView:
    """The same one twice is one reminder. Setting one isn't written in the history (D9)."""
    if attempt_id not in printer.print_answers(session, [attempt_id]):
        raise NotFoundError("This print does not exist.")

    if not spools.list_stock(session, [spool_id]):
        raise InvalidInputError("Choose a spool.", code="spool_gone")

    session.execute(
        insert(ReminderRow)
        .values(id=new_id(), attempt_id=attempt_id, spool_id=spool_id, created_at=utc_now())
        .on_conflict_do_nothing()
    )
    reminder_id = session.scalars(
        select(ReminderRow.id).where(
            ReminderRow.attempt_id == attempt_id, ReminderRow.spool_id == spool_id
        )
    ).one()

    return ReminderView(reminder_id=reminder_id, event_id=None)


def follow_reminders(session: Session, at: datetime) -> None:
    """Raises those whose print has ended, and closes those whose spool was weighed after it or
    whose print is confirmed with its grams."""
    rows = session.scalars(
        select(ReminderRow)
        .where(ReminderRow.done_at.is_(None))
        .order_by(ReminderRow.id)
        .with_for_update()
    ).all()

    if not rows:
        return

    answers = printer.print_answers(session, {row.attempt_id for row in rows})
    stock = {
        one.spool_id: one for one in spools.list_stock(session, [row.spool_id for row in rows])
    }
    waiting = {one.attempt_id for one in printer.unsettled_prints(session)}
    ended = _ended_prints(session)

    for row in rows:
        answer = answers.get(row.attempt_id)
        spool = stock.get(row.spool_id)

        if spool is None or (answer is not None and not _has_ended(answer, ended)):
            continue

        done = _done_how(row, answer, spool, waiting, ended)

        if done is not None:
            if row.raised_at is not None:
                plan_alerts.reminder_is_done(session, row.id, done.value, at)

            row.done_at = at
            row.done_how = done
        elif row.raised_at is None:
            row.raised_at = at
            plan_alerts.remind(session, row.id, spool, row.attempt_id, at)

    session.flush()


def _has_ended(answer: PrintAnswers, ended: dict[UUID, datetime]) -> bool:
    return not answer.is_running or answer.attempt_id in ended


def _done_how(
    row: ReminderRow,
    answer: PrintAnswers | None,
    spool: SpoolStock,
    waiting: set[UUID],
    ended: dict[UUID, datetime],
) -> ReminderDone | None:
    # Merged or removed: nothing of it is left to weigh.
    if answer is None or (answer.usage_confirmed and row.attempt_id not in waiting):
        return ReminderDone.CONFIRMED

    ended_at = ended.get(row.attempt_id)

    if ended_at is not None and spool.measured_at is not None and spool.measured_at >= ended_at:
        return ReminderDone.WEIGHED

    return None


def _ended_prints(session: Session) -> dict[UUID, datetime]:
    """With the end of each, also of one that was written down and is over by its estimate."""
    found = {
        one.attempt_id: one.ended_by
        for one in printer.unsettled_prints(session)
        if one.ended_by is not None
    }
    now = read_plan_now(session)

    if now is not None:
        for one in now.open_prints:
            if one.has_ended and one.ends_at is not None:
                found[one.attempt_id] = one.ends_at

    return found

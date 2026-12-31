"""Reminders ("Remind me after Frame"): an alert once that print has ended."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import false, or_, select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor, LinkedItem
from filamentry.core.clock import utc_now
from filamentry.core.errors import InvalidInputError, NotFoundError
from filamentry.planner import plan_alerts, plan_store
from filamentry.planner.follow import print_log
from filamentry.planner.follow.facts import read_plan_now
from filamentry.planner.follow.reminded_prints import prints_waited_for
from filamentry.planner.models import RunRow
from filamentry.planner.plan_contracts import ReminderDone
from filamentry.planner.plan_models import ReminderRow
from filamentry.planner.schemas_follow import ReminderView
from filamentry.printer import service as printer
from filamentry.printer.contracts import PrintAnswers, SourceKind
from filamentry.spools import service as spools
from filamentry.spools.contracts import SpoolStock


def add_reminder(
    session: Session,
    actor: Actor,
    attempt_id: UUID | None,
    spool_id: UUID,
    *,
    run_id: UUID | None = None,
) -> ReminderView:
    """About a planned print or an attempt, never both. The same one twice is one reminder, also
    when a planned print has started and is named by its attempt. Setting one isn't written in the
    history (D9)."""
    # Two devices can name the same print, one by its plate and one by its attempt. The database
    # doesn't see that those are the same.
    plan_store.lock_planner(session)
    run_id, attempt_id = _named_print(session, run_id, attempt_id)

    if not spools.list_stock(session, [spool_id]):
        raise InvalidInputError("Choose a spool.", code="spool_gone")

    row = session.scalars(
        select(ReminderRow)
        .where(
            ReminderRow.spool_id == spool_id,
            or_(
                ReminderRow.run_id == run_id if run_id is not None else false(),
                # Also one from before that print was linked to its plate.
                ReminderRow.attempt_id == attempt_id if attempt_id is not None else false(),
            ),
        )
        .order_by(ReminderRow.created_at, ReminderRow.id)
    ).first()

    if row is None:
        row = ReminderRow(
            run_id=run_id, attempt_id=attempt_id if run_id is None else None, spool_id=spool_id
        )
        session.add(row)
        session.flush()

    return ReminderView(reminder_id=row.id)


def remove_reminder(session: Session, reminder_id: UUID) -> None:
    """Undo of setting one. Its alert goes too, if it has one. One that is gone stays gone."""
    row = session.get(ReminderRow, reminder_id, with_for_update=True, populate_existing=True)

    if row is None:
        return

    if row.raised_at is not None and row.done_at is None:
        plan_alerts.reminder_is_withdrawn(session, row.id, weighing_clock(session))

    session.delete(row)
    session.flush()


def weighing_clock(session: Session) -> datetime:
    """A sample spool is weighed on the clock of the recording, and an own one on the real clock."""
    source = printer.source_state(session)

    return source.now if source.kind is SourceKind.DEMO else utc_now()


def _named_print(
    session: Session, run_id: UUID | None, attempt_id: UUID | None
) -> tuple[UUID | None, UUID | None]:
    """The planned print and its attempt, as far as each is there."""
    if (run_id is None) == (attempt_id is None):
        raise InvalidInputError("Name one print.", code="one_print")

    if run_id is not None:
        if session.get(RunRow, run_id) is None:
            raise NotFoundError("This plate isn't in your planner.")

        started = printer.attempts_for_runs(session, [run_id])

        return run_id, started[0].attempt_id if started else None

    assert attempt_id is not None  # noqa: S101 - checked above

    if attempt_id not in printer.print_answers(session, [attempt_id]):
        raise NotFoundError("This print does not exist.")

    return print_log.planned_run_of(session, attempt_id), attempt_id


def follow_reminders(session: Session, at: datetime) -> None:
    """Raises those whose print has ended, and closes those whose spool was weighed after it or
    whose print is confirmed with its grams. Those of sample spools rest beside another source, as
    the sample plan does."""
    rows = session.scalars(
        select(ReminderRow)
        .where(ReminderRow.done_at.is_(None))
        .order_by(ReminderRow.id)
        .with_for_update()
    ).all()

    if not rows:
        return

    prints = prints_waited_for(session, rows)
    answers = printer.print_answers(session, set(prints.values()))
    stock = {
        one.spool_id: one for one in spools.list_stock(session, [row.spool_id for row in rows])
    }
    waiting = {one.attempt_id for one in printer.unsettled_prints(session)}
    ended = _ended_prints(session)
    follows_demo = printer.source_state(session).kind is SourceKind.DEMO

    for row in rows:
        attempt_id = prints.get(row.id)
        spool = stock.get(row.spool_id)

        if spool is not None and spool.simulated and not follows_demo:
            continue

        if attempt_id is None:
            # The plate is still to print, or its start or link was taken back.
            _wait_again(session, row, at)
            continue

        answer = answers.get(attempt_id)

        if spool is None:
            continue

        if answer is not None and not _has_ended(answer, ended):
            _wait_again(session, row, at)
            continue

        done = _done_how(attempt_id, answer, spool, waiting, ended)

        if done is not None:
            if row.raised_at is not None:
                plan_alerts.reminder_is_done(session, row.id, done.value, at)

            row.done_at = at
            row.done_how = done
        elif row.raised_at is None:
            row.raised_at = at
            name = None if answer is None else answer.name
            plan_alerts.remind(session, row.id, spool, LinkedItem("attempt", attempt_id, name), at)

    session.flush()


def _wait_again(session: Session, row: ReminderRow, at: datetime) -> None:
    """Its print hasn't ended after all, so there is nothing to weigh yet."""
    if row.raised_at is None:
        return

    plan_alerts.reminder_is_withdrawn(session, row.id, at)
    row.raised_at = None


def _has_ended(answer: PrintAnswers, ended: dict[UUID, datetime]) -> bool:
    return not answer.is_running or answer.attempt_id in ended


def _done_how(
    attempt_id: UUID,
    answer: PrintAnswers | None,
    spool: SpoolStock,
    waiting: set[UUID],
    ended: dict[UUID, datetime],
) -> ReminderDone | None:
    # Merged or removed: nothing of it is left to weigh.
    if answer is None or (answer.usage_confirmed and attempt_id not in waiting):
        return ReminderDone.CONFIRMED

    ended_at = ended.get(attempt_id)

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

"""What ``printer`` tells about a print, so that its filament is held."""

from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError
from filamentry.spools import run_links
from filamentry.spools.attempts import lock_attempt
from filamentry.spools.books import load_books
from filamentry.spools.free_filament_types import FreeFilament
from filamentry.spools.models import AttemptUsage
from filamentry.spools.print_contracts import PrintReport
from filamentry.spools.print_facts import open_uses
from filamentry.spools.print_rows import load_prints, stored_uses
from filamentry.spools.reservation_rows import lock_runs
from filamentry.spools.stock import lock_spools, lock_spools_in_use, mark_stock_changed


def report_print(session: Session, report: PrintReport) -> bool:
    """Stores what is known about a print. False: nothing new, and nothing is written.

    The spools of the print follow from this and from what the owner said is in the slots, and are
    worked out at every read. Send it after every change of a print, and again now and then for the
    open ones: an estimate can become old while a print waits.

    Links the print to ``planned_run_id`` like ``link_run``. Taking a link away needs
    ``unlink_run``, because somebody has to say what the plate gets back.

    ASSUMPTION(print-report-refresh): the printer module sends its open prints again every minute,
    and the planner before it accepts a plan. Nothing here notices an estimate that became old.
    """
    with session.begin_nested():
        attempt = lock_attempt(session, report.attempt_id)
        told = _as_stored(attempt, report)
        is_new_link = report.planned_run_id not in (None, attempt.planned_run_id)

        if attempt.uses is not None and not is_new_link and _stored(attempt) == told:
            return False

        _refuse_another_kind(attempt, report)

        if is_new_link and report.planned_run_id is not None:
            # A link and a report can each change other spools, so all are locked up front.
            lock_runs(session, [report.planned_run_id])
            lock_spools_in_use(session)

        before = _held_by(session, attempt)

        for name, value in told.items():
            setattr(attempt, name, value)

        session.flush()

        if is_new_link and report.planned_run_id is not None:
            run_links.link_run(session, report.attempt_id, report.planned_run_id)

        after = _held_by(session, attempt)
        changed = {
            spool_id
            for spool_id in before.keys() | after.keys()
            if before.get(spool_id) != after.get(spool_id)
        }

        if changed:
            lock_spools(session, changed)
            mark_stock_changed(session, changed)

    return True


def _as_stored(attempt: AttemptUsage, report: PrintReport) -> dict[str, Any]:
    ended_by = report.times.ended_by

    # A result without an end: it ended at the latest when that was first told.
    if ended_by is None and report.has_ended:
        ended_by = attempt.reported_ended_by or utc_now()

    return {
        "simulated": report.simulated,
        "label": report.label,
        "printer_id": report.printer_id,
        "reported_started_at": report.times.started_at,
        "reported_ended_after": report.times.ended_after,
        "reported_ended_by": ended_by,
        "running_seen_at": report.running_seen_at,
        "result": report.result,
        "uses": stored_uses(report.uses),
        "is_removed": report.removed,
        "same_print_open": report.same_print_open,
    }


def _stored(attempt: AttemptUsage) -> dict[str, Any]:
    return {
        "simulated": attempt.simulated,
        "label": attempt.label,
        "printer_id": attempt.printer_id,
        "reported_started_at": attempt.reported_started_at,
        "reported_ended_after": attempt.reported_ended_after,
        "reported_ended_by": attempt.reported_ended_by,
        "running_seen_at": attempt.running_seen_at,
        "result": attempt.result,
        "uses": attempt.uses,
        "is_removed": attempt.is_removed,
        "same_print_open": attempt.same_print_open,
    }


def _refuse_another_kind(attempt: AttemptUsage, report: PrintReport) -> None:
    is_known = attempt.uses is not None or attempt.settlement_number > 0

    if is_known and attempt.simulated != report.simulated:
        raise ConflictError(
            "A demo print cannot become a print of your own, or the other way around.",
            code="simulation_mismatch",
        )


def _held_by(session: Session, attempt: AttemptUsage) -> dict[UUID, FreeFilament]:
    """The spools it holds without a confirmed line, with what is free on each.

    Compared as a whole, so a report that changes nothing for a plan leaves the stock alone: the
    moment that it was last seen running is new every time.
    """
    rows = load_prints(session, [AttemptUsage.attempt_id == attempt.attempt_id])
    held = {use.spool.spool_id for use in open_uses(rows, rows.attempts[attempt.attempt_id])}

    return {spool_id: book.free for spool_id, book in load_books(session, held).items()}

"""What ``printer`` tells about a print, so that its filament is held."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, NotFoundError
from filamentry.spools import run_links
from filamentry.spools.administration import WeighedWhen
from filamentry.spools.attempts import lock_attempt
from filamentry.spools.books import load_books
from filamentry.spools.contracts import OWN_SLOTS
from filamentry.spools.free_filament_types import FreeFilament
from filamentry.spools.models import AttemptUsage, Spool, WeighIn
from filamentry.spools.open_uses import open_uses
from filamentry.spools.print_contracts import PrintReport
from filamentry.spools.print_rows import load_prints, merged_records, stored_uses, uses_of
from filamentry.spools.reservation_rows import lock_runs
from filamentry.spools.stock import (
    lock_spools,
    lock_spools_in_use,
    mark_stock_changed,
    refuse_other_kind,
)


def report_print(session: Session, report: PrintReport) -> bool:
    """Stores what is known about a print. False: nothing new, and nothing is written.

    The spools of the print follow from this and from what the owner said is in the slots, and are
    worked out at every read. Send it after every change of a print, and again now and then for the
    open ones: an estimate can become old while a print waits.

    Links the print to ``planned_run_id`` like ``link_run``. Taking a link away needs
    ``unlink_run``, because somebody has to say what the plate gets back.

    ASSUMPTION(print-report-refresh): the printer module sends its open prints again every minute,
    and the planner before it accepts a plan. Nothing here notices an estimate that became old. A
    print that is seen going on after the owner said that it had ended can't wait for that
    (``was_said_to_be_over``).
    """
    with session.begin_nested():
        attempt = lock_attempt(session, report.attempt_id)
        told = _as_stored(attempt, report)
        is_new_link = report.planned_run_id not in (None, attempt.planned_run_id)

        if attempt.uses is not None and not is_new_link and _stored(attempt) == told:
            return False

        _refuse_another_kind(attempt, report)
        _check_chosen_spools(session, attempt, report)

        if is_new_link and report.planned_run_id is not None:
            # A link and a report can each change other spools, so all are locked up front.
            lock_runs(session, [report.planned_run_id])
            lock_spools_in_use(session)

        before = _held_by(session, attempt)

        for name, value in told.items():
            setattr(attempt, name, value)

        session.flush()

        # It can have been linked before anybody knew what kind of print it was.
        if attempt.planned_run_id is not None:
            run_links.refuse_other_kind_of_plate(session, attempt, attempt.planned_run_id)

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


def was_said_to_be_over(session: Session, attempt_id: UUID, seen_running_at: datetime) -> bool:
    """Whether a spool was weighed "After it ended", while this print is seen running after that and
    nobody told so yet. Until it is told, that spool looks free."""
    attempt = session.get(AttemptUsage, attempt_id)

    if attempt is None:
        return False

    said = select(WeighIn.id).where(
        WeighIn.during_attempt_id.in_({attempt_id, *merged_records(attempt)}),
        WeighIn.relation == WeighedWhen.AFTER_END,
        WeighIn.undone_at.is_(None),
        WeighIn.place_at < seen_running_at,
    )

    if attempt.running_seen_at is not None:
        said = said.where(WeighIn.place_at >= attempt.running_seen_at)

    return session.scalar(said.limit(1)) is not None


def _as_stored(attempt: AttemptUsage, report: PrintReport) -> dict[str, Any]:
    ended_by = report.times.ended_by

    # A result without an end: it ended at the latest when that was first told.
    if ended_by is None and report.has_ended:
        ended_by = attempt.reported_ended_by or utc_now()

    seen = [
        moment for moment in (attempt.first_seen_at, report.running_seen_at) if moment is not None
    ]

    return {
        "simulated": report.simulated,
        "label": report.label,
        "printer_id": _slots_of(report),
        "reported_started_at": report.times.started_at,
        "reported_ended_after": report.times.ended_after,
        "reported_ended_by": ended_by,
        "running_seen_at": report.running_seen_at,
        "first_seen_at": min(seen, default=None),
        "result": report.result,
        "uses": stored_uses(report.uses),
        "is_removed": report.removed,
        "same_print_open": report.same_print_open,
        "merged_ids": sorted(str(record_id) for record_id in report.merged_ids),
        "later_part_ids": sorted(str(record_id) for record_id in report.later_part_ids),
    }


def _slots_of(report: PrintReport) -> UUID | None:
    """A print of the owner without a printer follows the owner's own slots."""
    if report.printer_id is None and not report.simulated:
        return OWN_SLOTS

    return report.printer_id


def _stored(attempt: AttemptUsage) -> dict[str, Any]:
    return {
        "simulated": attempt.simulated,
        "label": attempt.label,
        "printer_id": attempt.printer_id,
        "reported_started_at": attempt.reported_started_at,
        "reported_ended_after": attempt.reported_ended_after,
        "reported_ended_by": attempt.reported_ended_by,
        "running_seen_at": attempt.running_seen_at,
        "first_seen_at": attempt.first_seen_at,
        "result": attempt.result,
        "uses": attempt.uses,
        "is_removed": attempt.is_removed,
        "same_print_open": attempt.same_print_open,
        "merged_ids": attempt.merged_ids,
        "later_part_ids": attempt.later_part_ids,
    }


def _refuse_another_kind(attempt: AttemptUsage, report: PrintReport) -> None:
    is_known = attempt.uses is not None or attempt.settlement_number > 0

    if is_known and attempt.simulated != report.simulated:
        raise ConflictError(
            "A demo print cannot become a print of your own, or the other way around.",
            code="simulation_mismatch",
        )


def _check_chosen_spools(session: Session, attempt: AttemptUsage, report: PrintReport) -> None:
    """A demo print only holds sample spools, and any other print the owner's own.

    Only what is chosen now: a choice from before may be deleted since, and the print must still
    be able to report.
    """
    chosen_before = {use.chosen_spool_id for use in uses_of(attempt)}
    chosen = {
        use.chosen_spool_id
        for use in report.uses
        if use.chosen_spool_id is not None and use.chosen_spool_id not in chosen_before
    }

    if not chosen:
        return

    spools = session.scalars(select(Spool).where(Spool.id.in_(chosen))).all()

    if len(spools) != len(chosen):
        raise NotFoundError("This spool does not exist.", code="spool_not_found")

    for spool in spools:
        refuse_other_kind(spool, simulated=report.simulated)


def _held_by(session: Session, attempt: AttemptUsage) -> dict[UUID, FreeFilament]:
    """The spools that it holds or has a confirmed line for, with what is free on each.

    Compared as a whole, so a report that changes nothing for a plan leaves the stock alone: the
    moment that it was last seen running is new every time.
    """
    rows = load_prints(session, [AttemptUsage.attempt_id == attempt.attempt_id])
    held = {use.spool.spool_id for use in open_uses(rows, rows.attempts[attempt.attempt_id])}
    held |= {line.spool_id for line in rows.lines[attempt.attempt_id] if line.spool_id is not None}

    return {spool_id: book.free for spool_id, book in load_books(session, held).items()}

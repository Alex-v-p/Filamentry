"""Telling ``spools`` about every print, so that its filament is held while nobody knows the grams.

``report`` says what is known about one print: its times, how it ended, and per filament the slot
and the current estimate. Which spools that means, and what is free then, is decided in ``spools``.
Call it after every change of a print, before the print is linked to a planned run. The open prints
are also reported every minute (``report_open_prints``), because an estimate can become old and a
status can be lost without a change of the print itself.
"""

import logging
from collections.abc import Collection, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.core.database import unit_of_work
from filamentry.core.errors import DomainError
from filamentry.core.listeners import announce
from filamentry.core.signals import SignalState
from filamentry.printer import merged_records, print_entries, same_print
from filamentry.printer.contracts import (
    AttemptOrigin,
    AttemptState,
    PrinterObservation,
)
from filamentry.printer.models import Attempt, Job, Printer
from filamentry.printer.own_slots import OWN_CHANNELS, slots_id
from filamentry.printer.print_filaments import uses_of
from filamentry.printer.results import outcome_of
from filamentry.printer.saved_form import as_stored, line_identity
from filamentry.spools import service as spools
from filamentry.spools.contracts import (
    OWN_SLOTS,
    AttemptTimes,
    SettledLine,
    SettledUsageLine,
    SlotKind,
    UsageLine,
)
from filamentry.spools.print_contracts import PrintReport

logger = logging.getLogger(__name__)

_REFUSED = "Print %s could not be reported (%s)"

_RESULTS = (AttemptState.SUCCEEDED, AttemptState.FAILED, AttemptState.CANCELLED)


@dataclass(frozen=True)
class PrintChanged:
    """Announced with every report of a print, also when nothing about its filament is new."""

    attempt_id: UUID


# --- Reporting ------------------------------------------------------------------------------------


def report(session: Session, attempt: Attempt) -> bool:
    """Tells what is known about this print now. False: nothing new. Requires the print's lock.

    What it says can open or settle a line of a confirmed print, so its usage is read back.

    Imported history holds nothing and is never reported. A print that was merged into another one
    is reported as removed.
    """
    if attempt.origin == AttemptOrigin.IMPORTED:
        return False

    session.flush()
    is_running = attempt.state == AttemptState.RUNNING
    is_removed = attempt.merged_into_id is not None or attempt.removed_at is not None
    outcome = outcome_of(attempt)
    job = session.get(Job, attempt.observed_job_id) if attempt.observed_job_id else None
    merged = merged_records.merged_into(session, attempt.id)

    uses = () if is_removed else uses_of(session, attempt, job)
    if attempt.waiting_because == "same_print":
        covered = {
            UUID(line["spool_id"])
            for other in same_print.open_questions(session, attempt)
            if other.usage_confirmed
            for line in other.usage_lines
            if line.get("spool_id")
        }
        if covered:
            uses = tuple(replace(use, covered_by_other=tuple(sorted(covered))) for use in uses)
    is_new = spools.report_print(
        session,
        PrintReport(
            attempt_id=attempt.id,
            printer_id=slots_id(attempt.printer_id, simulated=attempt.simulated),
            label=attempt.label,
            simulated=attempt.simulated,
            planned_run_id=None if is_removed else attempt.planned_run_id,
            times=times_of(attempt),
            has_ended=not is_running,
            running_seen_at=_seen_running_at(attempt, job) if is_running else attempt.ended_after,
            result=outcome if outcome in _RESULTS else None,
            uses=uses,
            removed=is_removed,
            same_print_open=not is_removed and _is_never_confirmed_by_a_weighing(session, attempt),
            # In every report: one without them takes the answers about those records away.
            merged_ids=tuple(one.id for one in merged),
            later_part_ids=merged_records.later_part_ids(attempt, merged),
        ),
    )
    read_usage_again(session, attempt)
    announce(session, PrintChanged(attempt.id))

    return is_new


def _seen_running_at(attempt: Attempt, job: Job | None) -> datetime:
    """The owner who logs a print as still printing sees it at that moment."""
    if job is not None:
        return job.last_seen_at

    return attempt.logged_on_recording_at or attempt.created_at


def _is_never_confirmed_by_a_weighing(session: Session, attempt: Attempt) -> bool:
    """While a question is open, and while a saved result waits in the form: only saving that form
    counts, never "Save the 44 g with that print?"."""
    return attempt.waiting_because is not None or bool(same_print.open_questions(session, attempt))


def counted_now(attempt: Attempt) -> bool:
    """An owner logging now supplied no historical time. Keep public times blank."""
    return (
        attempt.origin == AttemptOrigin.MANUAL
        and attempt.started_at is None
        and attempt.ended_after is None
        and attempt.ended_by is not None
    )


def settlement_times(attempt: Attempt, lines: Sequence[UsageLine]) -> AttemptTimes:
    times = times_of(attempt)
    if counted_now(attempt) and not any(
        line.part_after_unknown or line.after_weigh_in_g is not None for line in lines
    ):
        # Order the debit at logging, without inventing a start on the print.
        return replace(times, started_at=times.ended_by)
    return times


def times_of(attempt: Attempt) -> AttemptTimes:
    """A print that was joined late started before it was seen, and nobody knows when."""
    return AttemptTimes(
        started_at=None if attempt.joined_late else attempt.started_at,
        ended_after=attempt.ended_after,
        ended_by=attempt.ended_by,
    )


def hold_prints(session: Session, attempt_ids: Collection[UUID]) -> None:
    """Locks these prints until the transaction ends, in ID order.

    A report can lock spools, and prints are locked before those everywhere. So a transaction about
    several prints holds all of them before its first report.
    """
    session.scalars(
        select(Attempt.id).where(Attempt.id.in_(attempt_ids)).order_by(Attempt.id).with_for_update()
    ).all()


def hold_same_prints(session: Session, attempt: Attempt) -> list[UUID]:
    """Locks the prints that may be the same as this one, for ``report_same_prints``."""
    same_ids = sorted(same_print.merge_candidates(session, attempt))
    hold_prints(session, same_ids)

    return same_ids


def report_same_prints(session: Session, same_ids: Collection[UUID]) -> None:
    """The prints that may be the same as another one wait for that answer too.

    Requires their locks. One that turned up since is told by the report of every minute.
    """
    for same_id in same_ids:
        report(session, session.get_one(Attempt, same_id, with_for_update=True))


def report_open_prints(
    session: Session,
    also_hold: Collection[UUID] = (),
    *,
    planned_run_ids: Collection[UUID] | None = None,
) -> None:
    """Every print that runs or waits for its grams, in one transaction.

    For whoever is about to rely on what is free: a new plan, a weighing. One that is refused keeps
    what was told about it before, and never stops what the owner is doing. ``also_hold``: prints
    that the caller changes afterwards, locked together with these. ``planned_run_ids``: for a
    caller that then changes what these hold. They and every spool are locked before the first
    report, which can lock a spool itself.
    """
    open_ids = _open_print_ids(session)
    hold_prints(session, {*open_ids, *also_hold})

    if planned_run_ids is not None:
        lock_spools(session, *planned_run_ids)

    for attempt_id in open_ids:
        attempt = session.get_one(Attempt, attempt_id, with_for_update=True)

        try:
            with session.begin_nested():
                report(session, attempt)
        except DomainError as refusal:
            logger.warning(_REFUSED, attempt_id, refusal.code)


def report_every_minute(factory: sessionmaker[Session]) -> None:
    """The same for the worker. One print that is refused leaves the others as they are.

    Also those that only the ledger knows to be open: a slot was changed while another request held
    the print, so nobody could tell it (``read_open_usage``). They hold a spool, so they belong in
    "Prints to confirm".
    """
    with unit_of_work(factory) as session:
        attempt_ids = sorted({*_open_print_ids(session), *spools.prints_with_open_lines(session)})

    for attempt_id in attempt_ids:
        try:
            with unit_of_work(factory) as session:
                attempt = session.get_one(Attempt, attempt_id, with_for_update=True)
                report(session, attempt)
        except DomainError as refusal:
            logger.warning(_REFUSED, attempt_id, refusal.code)


def _open_print_ids(session: Session) -> Sequence[UUID]:
    return session.scalars(
        select(Attempt.id)
        .where(
            Attempt.merged_into_id.is_(None),
            Attempt.removed_at.is_(None),
            Attempt.origin != AttemptOrigin.IMPORTED,
            or_(
                Attempt.state == AttemptState.RUNNING,
                Attempt.usage_confirmed.is_(False),
                Attempt.settlement_complete.is_(False),
            ),
        )
        .order_by(Attempt.id)
    ).all()


def lock_spools(session: Session, *planned_run_ids: UUID | None) -> None:
    """Before several steps that can each change what any spool holds: they are locked once, in
    order, so that two requests never wait for each other in a circle."""
    spools.lock_for_settlements(
        session,
        [run_id for run_id in planned_run_ids if run_id is not None],
        [stock.spool_id for stock in spools.list_stock(session)],
    )


# --- What the ledger says back --------------------------------------------------------------------


def read_usage_again(session: Session, attempt: Attempt) -> None:
    """Copies the confirmed usage from the ledger. A weighing or a slot change can settle an open
    line there, or open one, without a change of the print."""
    if not attempt.usage_confirmed or attempt.origin == AttemptOrigin.IMPORTED:
        return

    usage = spools.attempt_usage(session, attempt.id)
    lines = print_entries.retain(attempt.usage_lines, [stored_line(line) for line in usage.lines])

    # Only a real change: a form that is open on another device must not fail for nothing.
    if attempt.settlement_complete != usage.complete:
        attempt.settlement_complete = usage.complete

    if attempt.settlement_number != usage.settlement_number:
        attempt.settlement_number = usage.settlement_number

    if attempt.usage_lines != lines:
        attempt.usage_lines = lines


def read_open_usage(
    session: Session,
    also: Collection[UUID] = (),
    *,
    slots: UUID | None = None,
    since: datetime | None = None,
) -> None:
    """After a weighing, a slot change or an undo: which confirmed prints are complete now.

    Looks at the prints with unknown grams or an open line and at ``also``. With ``slots``, a set of
    slots, also at the prints from those that ended after ``since``: a slot change can open a line
    there.
    """
    session.flush()
    conditions = [
        Attempt.settlement_complete.is_(False),
        Attempt.usage_lines.contains([{"grams": None}]),
        Attempt.id.in_(also),
    ]

    if slots is not None and since is not None:
        prints_from_them = (
            Attempt.simulated.is_(False) if slots == OWN_SLOTS else Attempt.printer_id == slots
        )
        conditions.append(and_(prints_from_them, Attempt.ended_by > since))

    attempts = session.scalars(
        select(Attempt)
        .where(
            Attempt.usage_confirmed.is_(True),
            Attempt.merged_into_id.is_(None),
            Attempt.removed_at.is_(None),
            Attempt.origin != AttemptOrigin.IMPORTED,
            or_(*conditions),
        )
        .order_by(Attempt.id)
        # The spools are locked by now and prints go first, so this never waits for one. Whoever
        # holds it reads the ledger too, and the worker looks again within a minute.
        .with_for_update(skip_locked=True)
    ).all()

    for attempt in attempts:
        read_usage_again(session, attempt)


def stored_line(line: SettledLine | SettledUsageLine | UsageLine) -> dict[str, Any]:
    """A line of the ledger as the print keeps it. Always from the ledger, never from a form."""
    return as_stored(
        [
            UsageLine(
                line.spool_id,
                line.channel,
                line.grams,
                line.provenance,
                line.after_weigh_in_g,
                line.part_after_unknown,
                **line_identity(getattr(line, "line_id", None)),
            )
        ]
    )[0]


# --- Slots that the printer no longer has ---------------------------------------------------------


def end_missing_slots(session: Session, printer: Printer, observation: PrinterObservation) -> None:
    """The printer reports fewer slots: what the owner said is in the others left them now.

    The owner's own four always stay, so of an own printer only the slots beyond those can go.
    """
    reported = observation.channels
    is_own = not printer.simulated
    says_no_slots = is_own and reported.state is SignalState.UNSUPPORTED

    if not says_no_slots and (reported.state is not SignalState.FRESH or reported.value is None):
        return

    there = {channel.channel for channel in reported.value or ()}

    if is_own:
        there |= set(OWN_CHANNELS)

    slots = slots_id(printer.id, simulated=printer.simulated)
    at = observation.observed_at
    filled_in = {
        slot.channel
        for slot in spools.slots_at(session, slots, at)
        if slot.slot_kind is SlotKind.FEEDER
    }

    if filled_in - there:
        spools.end_slots(session, slots, there, at)

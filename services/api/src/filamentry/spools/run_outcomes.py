"""What happens to a run's reservations once it was printed: wait, close, reopen or restore."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.core.clock import utc_now
from filamentry.core.listeners import announce
from filamentry.spools.books import ACTIVE_STATES, SpoolBook, load_books
from filamentry.spools.contracts import AttemptTimes, ReservationState
from filamentry.spools.free_filament import confirmed_on_other_spools, what_is_free
from filamentry.spools.free_filament_types import HeldAs
from filamentry.spools.models import AttemptUsage, ReservationRow, SettlementLine
from filamentry.spools.print_contracts import ReturnReservation
from filamentry.spools.reservation_rows import lock_runs, rows_of_runs
from filamentry.spools.stock import lock_spools, mark_stock_changed


def await_settlement(session: Session, planned_run_id: UUID, times: AttemptTimes) -> None:
    """The run ended in any way: keep its reservation in full until the usage is confirmed.

    A hold whose print certainly ended before the spool's latest weigh-in no longer lowers the
    available grams: the scale has already seen that usage. The hold itself stays. Repeating it
    changes nothing; better times, known after a gap, replace the earlier ones. Without a known end
    it ended at the latest when this was first told.

    Writes no history: a reservation is no entry of its own, and the end of the print is written
    down by whoever saw it.

    Call ``link_run`` as well when the attempt is known: ``unlink_run`` only undoes the wait of a
    run that is linked to its attempt.
    """
    lock_runs(session, [planned_run_id])
    rows = [row for row in rows_of_runs(session, [planned_run_id]) if row.state in ACTIVE_STATES]
    outdated = [
        row
        for row in rows
        if row.state == ReservationState.HELD
        or (row.started_at, row.ended_after, row.ended_by)
        != (times.started_at, times.ended_after, times.ended_by or row.ended_by)
    ]

    if not outdated:
        return

    lock_spools(session, {row.spool_id for row in outdated})

    for row in outdated:
        _wait_for_usage(row, times)
    mark_stock_changed(session, {row.spool_id for row in outdated})


@dataclass(frozen=True)
class ConfirmedUsage:
    """What a settlement says about the reservations of its run."""

    attempt_id: UUID
    times: AttemptTimes
    lines: Sequence[SettlementLine]


def spools_of_run(session: Session, planned_run_id: UUID) -> set[UUID]:
    """The spools whose reservation a settlement of this run may change."""
    return {row.spool_id for row in rows_of_runs(session, [planned_run_id])}


def open_reservations(session: Session, planned_run_id: UUID) -> list[ReservationRow]:
    """Those that still keep filament. After a settlement: because what it used is unknown.

    Not one whose spool was weighed after the print: nothing can have come off since.
    """
    rows = [row for row in rows_of_runs(session, [planned_run_id]) if row.state in ACTIVE_STATES]
    books = load_books(session, {row.spool_id for row in rows})

    return [row for row in rows if is_still_held(books[row.spool_id], row)]


def is_still_held(book: SpoolBook, row: ReservationRow) -> bool:
    """Whether the reservation is still listed on its spool."""
    return any(
        hold.held_as is HeldAs.RESERVATION
        and (hold.planned_run_id, hold.channel) == (row.planned_run_id, row.channel)
        for hold in book.free.holds
    )


def close_reservations(
    session: Session, planned_run_id: UUID, usage: ConfirmedUsage
) -> list[ReservationRow]:
    """Brings the run's reservations in line with the confirmed usage; returns the changed ones.

    Requires the locks on the run and its spools. A reservation that ended stays ended, also when
    a correction makes the grams unknown after all: the open line then holds the spool (D6, route
    26). Only taking the whole usage back opens it again.
    """
    changed: list[ReservationRow] = []

    for row in rows_of_runs(session, [planned_run_id]):
        is_open = row.state in ACTIVE_STATES

        if not is_open and row.closed_by_attempt_id != usage.attempt_id:
            continue

        target = _state_after(row, usage.lines)

        if row.state == target or (target in ACTIVE_STATES and not is_open):
            continue

        if target is ReservationState.AWAITING_SETTLEMENT:
            _wait_for_usage(row, usage.times)
        else:
            row.state = target
            row.closed_by_attempt_id = usage.attempt_id
            # A correction can change how it was closed, not since when.
            row.closed_at = row.closed_at or utc_now()
        changed.append(row)

    session.flush()

    return changed


def _state_after(row: ReservationRow, lines: Sequence[SettlementLine]) -> ReservationState:
    """Filament that may be gone is never shown as free, so any doubt keeps the reservation."""
    on_channel = [
        line
        for line in lines
        if line.channel is None or row.channel is None or line.channel == row.channel
    ]
    of_spool = [line for line in on_channel if line.spool_id == row.spool_id]

    # Known enough: the grams, or at least what came off after the last weighing.
    if any(
        line.grams is None and (line.after_weigh_in_g is None or line.part_after_unknown)
        for line in of_spool
    ):
        return ReservationState.AWAITING_SETTLEMENT
    if any(line.grams or line.after_weigh_in_g is not None for line in of_spool):
        return ReservationState.CONSUMED
    # 0 g on an unknown spool says that there was no other spool.
    if not of_spool and any(line.spool_id is None and line.grams != 0 for line in on_channel):
        return ReservationState.AWAITING_SETTLEMENT

    return ReservationState.RELEASED


def reopen_reservations(session: Session, attempt: AttemptUsage) -> list[ReservationRow]:
    """Everything the print had confirmed is taken back, so its plate waits for usage again.

    The rows keep ``closed_by_attempt_id``. Their filament was free for a while, so giving them
    back to the plate must look at what was promised since (``restore_reservations``).
    """
    if attempt.planned_run_id is None:
        return []

    reopened = [
        row
        for row in rows_of_runs(session, [attempt.planned_run_id])
        if row.closed_by_attempt_id == attempt.attempt_id
    ]
    times = AttemptTimes(attempt.started_at, attempt.ended_after, attempt.effective_at)

    for row in reopened:
        _wait_for_usage(row, times)

    session.flush()

    return reopened


@dataclass(frozen=True)
class RestoredReservations:
    """Reservations that are held again, by what they were before.

    ``short_g``: per spool, how much is missing for what the run needs. ``is_restored`` False: what
    had ended stays so, and the plate has nothing reserved until there is a new plan.
    """

    closed: list[ReservationRow]  # was consumed or released, so this filament comes back
    waiting: list[ReservationRow]  # always waited for usage, so this filament was never free
    short_g: Mapping[UUID, Decimal]
    changed_spools: set[UUID]
    is_restored: bool = True


@dataclass(frozen=True)
class GivenUpAsked:
    """A question: will this planned print, that has no print any more, never be printed? Whoever
    planned it listens (``core/listeners.py``) and then puts it in ``given_up``."""

    planned_run_id: UUID
    given_up: set[UUID] = field(default_factory=set)


def restore_reservations(
    session: Session, planned_run_id: UUID, attempt_id: UUID, wanted: ReturnReservation
) -> RestoredReservations:
    """The attempt was not this run after all, so the run still has to be printed.

    Requires the locks on the run, its attempt and its spools, and that the two are unlinked. Never
    refuses: a plate whose filament is gone or was promised elsewhere comes back short, or with
    ``IF_IT_FITS`` not at all. A used up spool can't hold anything, so its plate doesn't come back.
    Nor does one that was given up meanwhile: all it kept comes free.
    """
    rows = rows_of_runs(session, [planned_run_id])
    asked = GivenUpAsked(planned_run_id)
    announce(session, asked)

    if planned_run_id in asked.given_up:
        return _let_go(session, rows, attempt_id)

    # Also those that wait again because the usage was taken back.
    closed = [row for row in rows if row.closed_by_attempt_id == attempt_id]
    waiting = [
        row
        for row in rows
        if row.state == ReservationState.AWAITING_SETTLEMENT and row not in closed
    ]
    changed_spools = {row.spool_id for row in [*closed, *waiting]}

    # What waited goes back to being planned, and counts beside what may come back.
    for row in waiting:
        _hold_again(row)

    # They must not count themselves when asking whether they still fit.
    for row in closed:
        row.state = ReservationState.RELEASED

    session.flush()
    short_g, is_gone = _shortage(session, closed)
    is_refused = is_gone or (wanted is ReturnReservation.IF_IT_FITS and bool(short_g))

    if closed and is_refused:
        for row in closed:
            # No longer of this print: a new plan may reserve for the run again.
            row.closed_by_attempt_id = None
            row.closed_at = row.closed_at or utc_now()

        session.flush()

        return RestoredReservations([], waiting, short_g, changed_spools, is_restored=False)

    for row in closed:
        _hold_again(row)

    session.flush()

    return RestoredReservations(closed, waiting, short_g, changed_spools)


def _let_go(
    session: Session, rows: Sequence[ReservationRow], attempt_id: UUID
) -> RestoredReservations:
    kept = [
        row for row in rows if row.state in ACTIVE_STATES or row.closed_by_attempt_id == attempt_id
    ]

    for row in kept:
        row.state = ReservationState.RELEASED
        row.given_up_by_attempt_id = attempt_id
        row.closed_by_attempt_id = None
        row.closed_at = row.closed_at or utc_now()

    session.flush()

    return RestoredReservations([], [], {}, {row.spool_id for row in kept}, is_restored=False)


def take_up_again(session: Session, planned_run_id: UUID, attempt_id: UUID) -> set[UUID]:
    """The print is this run after all: holds what came free when it was unlinked from a run that
    was given up. Returns the spools of what is held again.

    Requires the locks on the run and its spools, and that the two are linked again. Per spool, and
    only when it still fits. Where it doesn't, or where the spool is used up, the print holds what
    any print without a reservation holds. A newer reservation of the run stays the only one.
    """
    rows = rows_of_runs(session, [planned_run_id])

    if any(row.state in ACTIVE_STATES for row in rows):
        return set()

    given_up = [row for row in rows if row.given_up_by_attempt_id == attempt_id]
    books = load_books(session, {row.spool_id for row in given_up})
    held_again: set[UUID] = set()

    for spool_id, book in books.items():
        of_spool = [row for row in given_up if row.spool_id == spool_id]
        needed_g = sum((row.reserved_g for row in of_spool), Decimal(0))
        # What the print holds or used by itself is in the reservation.
        others = what_is_free(confirmed_on_other_spools(book.facts, attempt_id), now=utc_now())

        if book.spool.retired_at is None and needed_g <= (others.new_plates_g or Decimal(0)):
            held_again.add(spool_id)

            for row in of_spool:
                _hold_again(row)

    session.flush()

    return held_again


def _shortage(session: Session, rows: Sequence[ReservationRow]) -> tuple[dict[UUID, Decimal], bool]:
    """Per spool, what these need beyond what new plates can get; and whether one is used up."""
    books = load_books(session, {row.spool_id for row in rows})
    needed: dict[UUID, Decimal] = {}

    for row in rows:
        needed[row.spool_id] = needed.get(row.spool_id, Decimal(0)) + row.reserved_g

    short_g = {
        spool_id: grams - available_g
        for spool_id, grams in needed.items()
        if grams > (available_g := books[spool_id].free.new_plates_g or Decimal(0))
    }

    return short_g, any(book.spool.retired_at is not None for book in books.values())


def _hold_again(row: ReservationRow) -> None:
    row.state = ReservationState.HELD
    row.started_at = None
    row.ended_after = None
    row.ended_by = None
    row.given_up_by_attempt_id = None
    row.closed_by_attempt_id = None
    row.closed_at = None


def _wait_for_usage(row: ReservationRow, times: AttemptTimes) -> None:
    row.state = ReservationState.AWAITING_SETTLEMENT
    row.started_at = times.started_at
    row.ended_after = times.ended_after
    row.ended_by = times.ended_by or row.ended_by or utc_now()
    row.closed_at = None

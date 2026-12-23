"""Filament that is promised to planned runs.

``held -> awaiting_settlement -> consumed | released``, or ``held -> released``. Lock order in the
whole module: attempt, planned runs, slots, spools.
"""

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import APP, ActivityEvent, Actor
from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.core.signals import Provenance
from filamentry.spools.balance import ACTIVE_STATES, ZERO
from filamentry.spools.contracts import (
    AttemptTimes,
    Reservation,
    ReservationLine,
    ReservationState,
)
from filamentry.spools.inputs import grams_change, grams_text, not_negative_grams
from filamentry.spools.models import ReservationRow, SettlementLine, Spool
from filamentry.spools.stock import (
    load_books,
    lock_spools,
    mark_stock_changed,
    refuse_over_allocation,
    refuse_retired,
)


def lock_runs(session: Session, planned_run_ids: Iterable[UUID]) -> None:
    """Reservations of a run change one request at a time. Take this before any spool lock."""
    for run_id in sorted(set(planned_run_ids)):
        session.execute(
            select(func.pg_advisory_xact_lock(func.hashtextextended(f"spools.run:{run_id}", 0)))
        )


def reservations_for_runs(
    session: Session, planned_run_ids: Sequence[UUID]
) -> dict[UUID, list[Reservation]]:
    """Every reservation of these runs, with its state and the estimate without margin.

    Oldest first, including the ones that a later plan released. A run without any has an empty
    list.
    """
    found: dict[UUID, list[Reservation]] = {run_id: [] for run_id in planned_run_ids}

    for row in _rows_of_runs(session, planned_run_ids):
        found[row.planned_run_id].append(Reservation(_line(row), ReservationState(row.state)))

    return found


# --- Planning -----------------------------------------------------------------------------------


def replace_reservations(
    session: Session,
    actor: Actor,
    *,
    release_runs: Sequence[UUID],
    reserve: Sequence[ReservationLine],
    expected_revisions: Mapping[UUID, int] | None = None,
) -> None:
    """Releases and reserves in one step: everything succeeds, or nothing changes.

    ``expected_revisions`` holds ``SpoolStock.stock_revision`` per spool as it was in the preview
    the owner accepts; a spool that changed since then is a conflict (``stock_changed``).

    Raises ConflictError (code ``not_enough_filament``) naming the spool and the shortfall when a
    spool would be over-allocated. Only ``held`` reservations can be released here. A line that is
    already held exactly like this stays as it is, so repeating the call changes nothing.
    """
    _check_lines(reserve)

    with session.begin_nested():
        _replace(session, actor, release_runs, reserve, expected_revisions or {})


def _replace(
    session: Session,
    actor: Actor,
    release_runs: Sequence[UUID],
    reserve: Sequence[ReservationLine],
    expected_revisions: Mapping[UUID, int],
) -> None:
    reserved_runs = {line.planned_run_id for line in reserve}
    lock_runs(session, {*release_runs, *reserved_runs})

    rows = _rows_of_runs(session, {*release_runs, *reserved_runs})
    _refuse_started_runs(rows)

    held = {_key(row): row for row in rows if row.state == ReservationState.HELD}
    kept = {_key(line) for line in reserve if _is_same(held.get(_key(line)), line)}
    to_release = [
        row for key, row in held.items() if key not in kept and row.planned_run_id in release_runs
    ]
    to_reserve = [line for line in reserve if _key(line) not in kept]
    released_keys = {_key(row) for row in to_release}
    still_held_runs = {
        row.planned_run_id
        for key, row in held.items()
        if key not in kept and key not in released_keys
    }

    if still_held_runs & reserved_runs:
        raise ConflictError(
            "This print already has other filament reserved. Release that first.",
            code="already_reserved",
        )

    if not to_release and not to_reserve:
        return

    spools = lock_spools(
        session,
        {row.spool_id for row in to_release}
        | {line.spool_id for line in reserve}
        | set(expected_revisions),
    )
    _refuse_changed_stock(spools, expected_revisions)

    for line in reserve:
        refuse_retired(spools[line.spool_id])

    for row in to_release:
        row.state = ReservationState.RELEASED
    # The old lines must be out of the unique index before the new ones go in.
    session.flush()
    session.add_all(_new_row(line) for line in to_reserve)
    session.flush()

    reserved_spools = {line.spool_id for line in reserve}
    refuse_over_allocation(load_books(session, reserved_spools))

    released_g = _total_per_spool((row.spool_id, row.reserved_g) for row in to_release)
    reserved_g = _total_per_spool((line.spool_id, line.reserved_g) for line in to_reserve)
    mark_stock_changed(session, {*released_g, *reserved_g})

    for spool_id in sorted({*released_g, *reserved_g}, key=lambda spool_id: spools[spool_id].code):
        _record_change(
            session,
            actor,
            spools[spool_id],
            released_g.get(spool_id, ZERO),
            reserved_g.get(spool_id, ZERO),
        )


def _check_lines(lines: Sequence[ReservationLine]) -> None:
    if len({_key(line) for line in lines}) != len(lines):
        raise InvalidInputError("The same print, spool and channel is listed twice.")

    for line in lines:
        if not_negative_grams(line.reserved_g, "reserved amount") == 0:
            raise InvalidInputError("A reservation must be more than 0 g.")

        not_negative_grams(line.estimate_g, "estimate")


def _refuse_started_runs(rows: Iterable[ReservationRow]) -> None:
    """A run that ended keeps its reservation until its usage is confirmed; a retry is a new run."""
    for row in rows:
        if row.state == ReservationState.AWAITING_SETTLEMENT:
            raise ConflictError(
                f"{row.label} has ended. Confirm what it used before planning its filament again.",
                code="reservation_awaiting_settlement",
                context={"planned_run_id": str(row.planned_run_id)},
            )

        if row.closed_by_attempt_id is not None:
            raise ConflictError(
                f"The usage of {row.label} is already confirmed. A retry is a new print.",
                code="run_already_settled",
                context={"planned_run_id": str(row.planned_run_id)},
            )


def _refuse_changed_stock(spools: Mapping[UUID, Spool], expected: Mapping[UUID, int]) -> None:
    changed = [
        spools[spool_id]
        for spool_id, revision in expected.items()
        if spools[spool_id].stock_revision != revision
    ]

    if changed:
        named = ", ".join(spool.label for spool in changed)
        raise ConflictError(
            f"The stock of {named} changed after this plan was made. Check the plan again.",
            code="stock_changed",
            context={"spool_ids": [str(spool.id) for spool in changed]},
        )


def _total_per_spool(amounts: Iterable[tuple[UUID, Decimal]]) -> dict[UUID, Decimal]:
    totals: dict[UUID, Decimal] = defaultdict(Decimal)

    for spool_id, grams in amounts:
        totals[spool_id] += grams

    return dict(totals)


def _record_change(
    session: Session, actor: Actor, spool: Spool, released_g: Decimal, reserved_g: Decimal
) -> None:
    """One event per spool and direction, so a spool's history shows both."""
    for action, verb, grams in (
        ("reservation.released", "Released", released_g),
        ("reservation.created", "Reserved", reserved_g),
    ):
        if grams == 0:
            continue

        activity.record(
            session,
            ActivityEvent(
                actor=actor,
                action=action,
                target_type="spool",
                target_id=spool.id,
                target_label=spool.label,
                summary=f"{verb} {grams_text(grams)} on {spool.label}.",
                changes={
                    "reserved_g": grams_change(grams, None)
                    if action == "reservation.released"
                    else grams_change(None, grams)
                },
            ),
        )


# --- After the print ----------------------------------------------------------------------------


def await_settlement(session: Session, planned_run_id: UUID, times: AttemptTimes) -> None:
    """The run ended in any way: keep its reservation in full until the usage is confirmed.

    A hold whose print certainly ended before the spool's latest weigh-in no longer lowers the
    available grams: the scale has already seen that usage. The hold itself stays. Repeating it
    changes nothing; better times, known after a gap, replace the earlier ones.
    """
    lock_runs(session, [planned_run_id])
    rows = [row for row in _rows_of_runs(session, [planned_run_id]) if row.state in ACTIVE_STATES]
    outdated = [
        row
        for row in rows
        if row.state == ReservationState.HELD
        or (row.started_at, row.ended_after, row.ended_by)
        != (times.started_at, times.ended_after, times.ended_by)
    ]

    if not outdated:
        return

    newly_ended = any(row.state == ReservationState.HELD for row in outdated)
    lock_spools(session, {row.spool_id for row in outdated})

    for row in outdated:
        _wait_for_usage(row, times)
    mark_stock_changed(session, {row.spool_id for row in outdated})

    if newly_ended:
        _record_run_event(
            session,
            "reservation.awaiting_usage",
            planned_run_id,
            f"{rows[0].label} ended. Its filament stays reserved until the usage is confirmed.",
        )


@dataclass(frozen=True)
class ConfirmedUsage:
    """What a settlement says about the reservations of its run."""

    attempt_id: UUID
    times: AttemptTimes
    lines: Sequence[SettlementLine]


def spools_of_run(session: Session, planned_run_id: UUID) -> set[UUID]:
    """The spools whose reservation a settlement of this run may change."""
    return {row.spool_id for row in _rows_of_runs(session, [planned_run_id])}


def close_reservations(session: Session, planned_run_id: UUID, usage: ConfirmedUsage) -> set[UUID]:
    """Brings the run's reservations in line with the confirmed usage; returns changed spools.

    Requires the locks on the run and its spools. Also used for a correction, which can reopen a
    reservation when an amount turns out to be unknown after all.
    """
    changed: set[UUID] = set()
    reopened: set[UUID] = set()

    for row in _rows_of_runs(session, [planned_run_id]):
        belongs_to_run_now = row.state in ACTIVE_STATES
        closed_by_this_attempt = row.closed_by_attempt_id == usage.attempt_id

        if not belongs_to_run_now and not closed_by_this_attempt:
            continue

        target = _state_after(row, usage.lines)

        if row.state == target:
            continue

        if target is ReservationState.AWAITING_SETTLEMENT:
            if not belongs_to_run_now:
                reopened.add(row.spool_id)
            _wait_for_usage(row, usage.times)
        else:
            row.state = target
            row.closed_by_attempt_id = usage.attempt_id
        changed.add(row.spool_id)

    session.flush()
    refuse_over_allocation(load_books(session, reopened))

    return changed


def _state_after(row: ReservationRow, lines: Sequence[SettlementLine]) -> ReservationState:
    """Filament that may be gone is never shown as free, so any doubt keeps the reservation."""
    on_channel = [
        line
        for line in lines
        if line.channel is None or row.channel is None or line.channel == row.channel
    ]
    of_spool = [line for line in on_channel if line.spool_id == row.spool_id]

    if any(line.grams is None for line in of_spool):
        return ReservationState.AWAITING_SETTLEMENT
    if any(line.grams for line in of_spool):
        return ReservationState.CONSUMED
    if not of_spool and any(line.spool_id is None for line in on_channel):
        return ReservationState.AWAITING_SETTLEMENT

    return ReservationState.RELEASED


def restore_reservations(session: Session, planned_run_id: UUID, attempt_id: UUID) -> set[UUID]:
    """The attempt was not this run after all, so the run still has to be printed.

    Requires the locks on the run and its spools. Raises ConflictError (``not_enough_filament``)
    when a spool can no longer carry the reservation.
    """
    restored: set[UUID] = set()

    for row in _rows_of_runs(session, [planned_run_id]):
        is_waiting = row.state == ReservationState.AWAITING_SETTLEMENT

        if is_waiting or row.closed_by_attempt_id == attempt_id:
            row.state = ReservationState.HELD
            row.started_at = None
            row.ended_after = None
            row.ended_by = None
            row.closed_by_attempt_id = None
            restored.add(row.spool_id)

    session.flush()
    refuse_over_allocation(load_books(session, restored))

    return restored


def record_run_closed(session: Session, planned_run_id: UUID) -> None:
    _record_run_event(
        session,
        "reservation.closed",
        planned_run_id,
        "Matched a confirmed print to this planned print and closed its reservation.",
    )


def record_run_restored(session: Session, planned_run_id: UUID) -> None:
    _record_run_event(
        session,
        "reservation.restored",
        planned_run_id,
        "Undid the match with a print and reserved the filament of this planned print again.",
    )


def _record_run_event(session: Session, action: str, planned_run_id: UUID, summary: str) -> None:
    activity.record(
        session,
        ActivityEvent(
            actor=APP,
            action=action,
            target_type="planned_run",
            target_id=planned_run_id,
            summary=summary,
        ),
    )


# --- Rows ---------------------------------------------------------------------------------------

type _Key = tuple[UUID, UUID, int | None]


def _rows_of_runs(session: Session, planned_run_ids: Iterable[UUID]) -> Sequence[ReservationRow]:
    return session.scalars(
        select(ReservationRow)
        .where(ReservationRow.planned_run_id.in_(set(planned_run_ids)))
        .order_by(ReservationRow.id)
        .execution_options(populate_existing=True)
    ).all()


def _key(item: ReservationRow | ReservationLine) -> _Key:
    return (item.planned_run_id, item.spool_id, item.channel)


def _is_same(row: ReservationRow | None, line: ReservationLine) -> bool:
    return row is not None and _line(row) == line


def _line(row: ReservationRow) -> ReservationLine:
    return ReservationLine(
        planned_run_id=row.planned_run_id,
        spool_id=row.spool_id,
        channel=row.channel,
        reserved_g=row.reserved_g,
        estimate_g=row.estimate_g,
        estimate_provenance=Provenance(row.estimate_provenance),
        label=row.label,
    )


def _new_row(line: ReservationLine) -> ReservationRow:
    return ReservationRow(
        planned_run_id=line.planned_run_id,
        spool_id=line.spool_id,
        channel=line.channel,
        reserved_g=line.reserved_g,
        estimate_g=line.estimate_g,
        estimate_provenance=line.estimate_provenance,
        label=line.label,
        state=ReservationState.HELD,
    )


def _wait_for_usage(row: ReservationRow, times: AttemptTimes) -> None:
    row.state = ReservationState.AWAITING_SETTLEMENT
    row.started_at = times.started_at
    row.ended_after = times.ended_after
    row.ended_by = times.ended_by
    row.closed_by_attempt_id = None

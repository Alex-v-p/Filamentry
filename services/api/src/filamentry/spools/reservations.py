"""Promising filament to planned runs, and taking it back while nothing has been printed."""

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import ActivityEvent, Actor
from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.spools.balance import ZERO
from filamentry.spools.contracts import Reservation, ReservationLine, ReservationState
from filamentry.spools.inputs import grams_change, grams_text, not_negative_grams
from filamentry.spools.models import ReservationRow, Spool
from filamentry.spools.reservation_rows import lock_runs, rows_of_runs, to_line
from filamentry.spools.stock import (
    load_books,
    lock_spools,
    mark_stock_changed,
    refuse_over_allocation,
    refuse_retired,
)


def reservations_for_runs(
    session: Session, planned_run_ids: Sequence[UUID]
) -> dict[UUID, list[Reservation]]:
    """Every reservation of these runs, with its state and the estimate without margin.

    Oldest first, including the ones that a later plan released. A run without any has an empty
    list.
    """
    found: dict[UUID, list[Reservation]] = {run_id: [] for run_id in planned_run_ids}

    for row in rows_of_runs(session, planned_run_ids):
        found[row.planned_run_id].append(Reservation(to_line(row), ReservationState(row.state)))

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
    the owner accepts; a spool that changed since then is a conflict (``stock_changed``), also when
    every line is already held. Accepting changes the revisions, so a repeat with the old ones is a
    conflict too: the caller recognises a repeated request by its own idempotency key.

    Raises ConflictError (code ``not_enough_filament``) naming the spool and the shortfall when a
    spool would be over-allocated. Only ``held`` reservations can be released here. A line that is
    already held exactly like this stays as it is, so repeating the call without revisions changes
    nothing.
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

    rows = rows_of_runs(session, {*release_runs, *reserved_runs})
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

    spools = lock_spools(
        session,
        {row.spool_id for row in to_release}
        | {line.spool_id for line in reserve}
        | set(expected_revisions),
    )
    _refuse_changed_stock(spools, expected_revisions)

    if not to_release and not to_reserve:
        return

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


type _Key = tuple[UUID, UUID, int | None]


def _key(item: ReservationRow | ReservationLine) -> _Key:
    return (item.planned_run_id, item.spool_id, item.channel)


def _is_same(row: ReservationRow | None, line: ReservationLine) -> bool:
    return row is not None and to_line(row) == line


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

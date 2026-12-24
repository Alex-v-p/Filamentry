"""Promising filament to planned runs, and taking it back while nothing has been printed."""

from collections.abc import Iterable, Mapping, Sequence
from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor, LinkedItem
from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.spools import history_reservation_text
from filamentry.spools.books import load_books
from filamentry.spools.contracts import (
    Reservation,
    ReservationLine,
    ReservationNote,
    ReservationState,
)
from filamentry.spools.inputs import not_negative_grams
from filamentry.spools.models import ReservationRow, Spool
from filamentry.spools.reservation_rows import held_filament, lock_runs, rows_of_runs, to_line
from filamentry.spools.run_outcomes import is_still_held
from filamentry.spools.stock import (
    lock_spools,
    mark_stock_changed,
    refuse_other_kind,
    refuse_retired,
    refuse_too_little,
)


def reservations_for_runs(
    session: Session, planned_run_ids: Sequence[UUID]
) -> dict[UUID, list[Reservation]]:
    """Every reservation of these runs, with its state and the estimate without margin.

    Oldest first, including the ones that a later plan released. A run without any has an empty
    list. One that waits for usage is released once its print is confirmed with unknown grams and
    the spool was weighed after the print: nothing can come off any more. Undoing that weighing
    brings it back.
    """
    found: dict[UUID, list[Reservation]] = {run_id: [] for run_id in planned_run_ids}
    rows = rows_of_runs(session, planned_run_ids)
    waiting = {row.spool_id for row in rows if row.state == ReservationState.AWAITING_SETTLEMENT}
    books = load_books(session, waiting)

    for row in rows:
        state = ReservationState(row.state)

        if state is ReservationState.AWAITING_SETTLEMENT and not is_still_held(
            books[row.spool_id], row
        ):
            state = ReservationState.RELEASED

        found[row.planned_run_id].append(Reservation(to_line(row), state))

    return found


# --- Planning -----------------------------------------------------------------------------------


def replace_reservations(
    session: Session,
    actor: Actor,
    *,
    release_runs: Sequence[UUID],
    reserve: Sequence[ReservationLine],
    expected_revisions: Mapping[UUID, int] | None = None,
    models: Sequence[LinkedItem] = (),
) -> ReservationNote:
    """Releases and reserves in one step: everything succeeds, or nothing changes.

    ``expected_revisions`` holds ``SpoolStock.stock_revision`` per spool as it was in the preview
    the owner accepts; a spool that changed since then is a conflict (``stock_changed``), also when
    every line is already held. Accepting changes the revisions, so a repeat with the old ones is a
    conflict too: the caller recognises a repeated request by its own idempotency key.

    New lines must fit in what new plates can get (``SpoolStock.available_g``), once what is
    released here is free again; else ConflictError (``not_enough_filament``) names each spool and
    how much it is short. A line that is already held exactly like this stays, also on a spool that
    became short since, so repeating the call without revisions changes nothing. Only ``held``
    reservations can be released here. A sample plate takes sample spools only, and any other the
    owner's own.

    Writes no history: the note is for the caller's entry about the plan. ``models`` are what the
    plates belong to, for that note: "six plates of NAS enclosure".
    """
    _check_lines(reserve)

    with session.begin_nested():
        return _replace(session, actor, release_runs, reserve, expected_revisions or {}, models)


def _replace(
    session: Session,
    actor: Actor,
    release_runs: Sequence[UUID],
    reserve: Sequence[ReservationLine],
    expected_revisions: Mapping[UUID, int],
    models: Sequence[LinkedItem],
) -> ReservationNote:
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
        unchanged = held_filament(session, [held[key] for key in kept])

        return history_reservation_text.plan_note(actor, unchanged, unchanged, models)

    for line in reserve:
        refuse_retired(spools[line.spool_id])
        refuse_other_kind(spools[line.spool_id], simulated=line.simulated)

    before = held_filament(session, [*to_release, *(held[key] for key in kept)])

    for row in to_release:
        row.state = ReservationState.RELEASED
    # The old lines must be out of the unique index before the new ones go in.
    session.flush()
    _refuse_what_does_not_fit(session, to_reserve)
    added = [_new_row(line) for line in to_reserve]
    session.add_all(added)
    session.flush()

    mark_stock_changed(session, {row.spool_id for row in [*to_release, *added]})

    after = held_filament(session, [*added, *(held[key] for key in kept)])

    return history_reservation_text.plan_note(actor, before, after, models)


def _refuse_what_does_not_fit(session: Session, lines: Sequence[ReservationLine]) -> None:
    needed: dict[UUID, Decimal] = {}

    for line in lines:
        needed[line.spool_id] = needed.get(line.spool_id, Decimal(0)) + line.reserved_g

    refuse_too_little(load_books(session, needed), needed)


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
        waste_missing=line.waste_missing,
        simulated=line.simulated,
        label=line.label,
        state=ReservationState.HELD,
    )

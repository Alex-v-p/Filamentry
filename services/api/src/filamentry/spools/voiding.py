"""Taking back everything that a print booked, and moving usage to another spool."""

from collections.abc import Sequence
from dataclasses import replace
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.core.errors import ConflictError
from filamentry.core.idempotency import run_once
from filamentry.spools import run_outcomes
from filamentry.spools.attempts import active_lines, lock_attempt
from filamentry.spools.contracts import (
    AttemptTimes,
    PrintChanges,
    Settlement,
    SettlementResult,
    SlotKind,
    UsageLine,
)
from filamentry.spools.forms_shown import can_close_question
from filamentry.spools.free_filament_order import Order
from filamentry.spools.models import AttemptUsage
from filamentry.spools.partial_usage import as_usage, held_spools
from filamentry.spools.placement import Placement, load_placement
from filamentry.spools.print_answers import measured_by_weighing, spools_of_print
from filamentry.spools.print_contracts import (
    Measured,
    NotMeasured,
    SpoolChange,
    UsageMove,
    VoidedUsage,
    VoidReason,
)
from filamentry.spools.print_rows import is_logged, places_when_named
from filamentry.spools.reservation_rows import lock_runs
from filamentry.spools.run_links import lock_for_settlements
from filamentry.spools.settlement_history import left_on
from filamentry.spools.settlement_result import describe_settlement
from filamentry.spools.settlements import add_number, replace_lines, settle_now
from filamentry.spools.stock import lock_spools, lock_spools_in_use, mark_stock_changed

_ZERO = Decimal(0)


class _Receipt(BaseModel):
    """What is stored per request key."""

    number: int


def void_usage(
    session: Session, attempt_id: UUID, request_key: str, *, because: VoidReason
) -> VoidedUsage:
    """Nothing is confirmed any more: the grams go back, and the print holds its spools again.

    The reservations of its planned run wait for usage again; ``unlink_run`` gives them back to the
    plate. Repeating it changes nothing. Writes no history: the caller's entry about the merge, the
    removal or the undo says it.
    """
    voided = VoidedUsage(changed=False, number=0)

    def void_once() -> _Receipt:
        nonlocal voided
        voided = _void(session, attempt_id, because)

        return _Receipt(number=voided.number)

    with session.begin_nested():
        receipt = run_once(
            session,
            scope=f"spools.void:{attempt_id}",
            key=request_key,
            request={"because": because},
            result_type=_Receipt,
            operation=void_once,
        )

    return replace(voided, number=receipt.number)


def _void(session: Session, attempt_id: UUID, because: VoidReason) -> VoidedUsage:
    attempt = lock_attempt(session, attempt_id)

    if not attempt.is_settled:
        return VoidedUsage(changed=False, number=attempt.settlement_number)

    run_id = attempt.planned_run_id
    run_spools: set[UUID] = set()

    if run_id is not None:
        lock_runs(session, [run_id])
        run_spools = run_outcomes.spools_of_run(session, run_id)

    lines = active_lines(session, attempt_id)
    used = {line.spool_id for line in lines if line.spool_id is not None}
    unallocated = any(line.spool_id is None for line in lines)
    if unallocated:
        lock_spools_in_use(session, used | run_spools)
    else:
        lock_spools(session, used | run_spools)
    held_before = held_spools(session, attempt) if unallocated else set()
    before = left_on(session, used)

    replace_lines(session, lines, add_number(session, attempt, void_reason=because))
    run_outcomes.reopen_reservations(session, attempt)
    changed = held_before ^ held_spools(session, attempt) if unallocated else set()
    mark_stock_changed(session, used | run_spools | changed)

    after = left_on(session, used)

    return VoidedUsage(
        changed=True,
        number=attempt.settlement_number,
        went_back=tuple(
            SpoolChange(spool_id, before[spool_id], after[spool_id])
            for spool_id in sorted(used)
            if before[spool_id] != after[spool_id]
        ),
    )


# --- Moving ---------------------------------------------------------------------------------------


class _MovedReceipt(BaseModel):
    moved: bool = True
    events: dict[UUID, UUID] = {}


def move_usage(
    session: Session, actor: Actor, moves: Sequence[UsageMove], request_key: str
) -> list[SettlementResult]:
    """Confirmed prints were charged to the wrong spool: all of them move, or none (H33.7).

    A line with unknown grams moves along and stays unknown. Known grams that it joins on the other
    spool stay, as "at least" so much. One history entry per print, which can be undone, also when
    several of its lines move: they are one settlement, so none of them outdates another. Raises
    ConflictError: ``settlement_outdated`` when a print was corrected since, ``nothing_to_move``
    when it has no filament of that spool.
    """
    in_order = sorted(
        moves,
        key=lambda move: (
            move.attempt_id,
            move.from_spool_id,
            move.to_spool_id,
            move.channel or 0,
        ),
    )
    changed = False

    def move_once() -> _MovedReceipt:
        nonlocal changed
        events = _move_all(session, actor, in_order)
        changed = True

        return _MovedReceipt(events=events)

    with session.begin_nested():
        receipt = run_once(
            session,
            scope="spools.move",
            key=request_key,
            request={
                "moves": [
                    [
                        str(move.attempt_id),
                        move.settlement_number,
                        str(move.from_spool_id),
                        str(move.to_spool_id),
                        move.channel,
                    ]
                    for move in in_order
                ]
            },
            result_type=_MovedReceipt,
            operation=move_once,
        )

    return [
        replace(
            describe_settlement(session, move.attempt_id, changed),
            event_id=receipt.events.get(move.attempt_id),
        )
        for move in in_order
    ]


def _move_all(session: Session, actor: Actor, moves: Sequence[UsageMove]) -> dict[UUID, UUID]:
    # Prints, then plan runs, then spools: the same order as everywhere.
    attempts = {move.attempt_id: lock_attempt(session, move.attempt_id) for move in moves}
    lock_for_settlements(
        session,
        [one.planned_run_id for one in attempts.values() if one.planned_run_id is not None],
        [spool_id for move in moves for spool_id in (move.from_spool_id, move.to_spool_id)],
    )

    events = {}
    for attempt_id, attempt in attempts.items():
        of_print = [move for move in moves if move.attempt_id == attempt_id]
        placement = load_placement(session, attempt, {move.to_spool_id for move in of_print})
        _, _, event_id = settle_now(
            session,
            actor,
            Settlement(
                attempt_id=attempt.attempt_id,
                planned_run_id=None,
                times=AttemptTimes(attempt.started_at, attempt.ended_after, attempt.effective_at),
                lines=_moved_lines(session, attempt, of_print, placement),
                request_key="",
                corrects=_number_read(attempt, of_print),
                simulated=attempt.simulated,
                moved=tuple(move.between for move in of_print),
                also=PrintChanges(
                    facts={"moved_channels": [move.named_in or move.channel for move in of_print]}
                ),
            ),
        )
        if event_id is not None:
            events[attempt_id] = event_id

    return events


def _number_read(attempt: AttemptUsage, moves: Sequence[UsageMove]) -> int:
    """The settlement that the moves are about. One that is outdated makes all of them so."""
    numbers = {move.settlement_number for move in moves}
    outdated = numbers - {attempt.settlement_number}

    return min(outdated or numbers)


def _moved_lines(
    session: Session, attempt: AttemptUsage, moves: Sequence[UsageMove], placement: Placement
) -> tuple[UsageLine, ...]:
    """The lines of the print after all of its moves. Every line moves once at most."""
    active = active_lines(session, attempt.attempt_id)
    lines = [as_usage(line) for line in active]
    questions = {
        line.line_id
        for line in active
        if can_close_question(line, provisional=True, whole_print_move=True)
    }

    for move in moves:
        if not any(move.between.takes(line.spool_id, line.channel) for line in lines):
            raise ConflictError(
                "This print has no filament of that spool any more.", code="nothing_to_move"
            )

    found: list[UsageLine] = []
    moving: list[UsageLine] = []

    for line in lines:
        taken_by = next(
            (move for move in moves if move.between.takes(line.spool_id, line.channel)), None
        )

        if taken_by is None:
            found.append(line)
        else:
            is_unclear = placement.order_of(taken_by.to_spool_id) is Order.AROUND_ANCHOR
            moved = _on_other_spool(line, taken_by.to_spool_id, is_unclear=is_unclear)
            named_in = taken_by.named_in
            if isinstance(named_in, int):
                moved = replace(moved, channel=named_in, from_holder=False)
            elif named_in == SlotKind.EXTERNAL:
                moved = replace(moved, from_holder=True)
            moving.append(moved)

    found = _with_slot_of(attempt, found, moving)
    on_scale = measured_by_weighing(session, attempt.attempt_id)

    for number, moved in enumerate(moving):
        assert moved.spool_id is not None  # noqa: S101 - it was moved to a spool
        same = next((one for one in found if _place(one) == _place(moved)), None)

        if same is None:
            found.append(moved)
            continue

        if same.line_id in questions and _whole_slot(session, attempt, moved):
            # Accepting the whole-print correction answers the slot's own question.
            # It contributes no extra, unknown grams to the moved amount.
            found[found.index(same)] = moved
            continue

        measured = on_scale.get(moved.spool_id)
        elsewhere = [
            line
            for line in (*found, *moving[number + 1 :])
            if line.spool_id == moved.spool_id and _place(line) != _place(moved)
        ]
        found[found.index(same)] = _joined(
            same,
            moved,
            is_unclear=placement.order_of(moved.spool_id) is Order.AROUND_ANCHOR,
            measured_g=_left_for_line(measured, elsewhere),
        )

    return tuple(found)


def _whole_slot(session: Session, attempt: AttemptUsage, moved: UsageLine) -> bool:
    places = [
        place
        for place in spools_of_print(session, attempt.attempt_id)
        if place.channel == moved.channel
    ]
    return (
        len(places) == 1
        and places[0].spool_id == moved.spool_id
        and not places[0].from_uncertain_swap
        and places[0].in_slot_from is None
        and places[0].in_slot_until is None
    )


def _left_for_line(
    measured: Measured | NotMeasured | None, elsewhere: Sequence[UsageLine]
) -> Decimal | None:
    """What the scale says about one line. It weighs the whole spool, so what is known to have come
    from its other slots (``elsewhere``) goes off."""
    if not isinstance(measured, Measured):
        return None

    return measured.used_g - sum(map(_known_part, elsewhere), _ZERO)


def _with_slot_of(
    attempt: AttemptUsage, staying: Sequence[UsageLine], moving: Sequence[UsageLine]
) -> list[UsageLine]:
    """A line without a slot gets the one that its spool was in when the owner named it, when grams
    from that slot join it. A move onto the holder also needs that number so its
    unnumbered line stays separate from the feeder."""
    if not is_logged(attempt):
        return list(staying)

    arriving = {_place(line) for line in moving}
    taken = {_place(line) for line in staying}
    found = []

    for line in staying:
        channel = (
            _slot_when_named(attempt, line.spool_id)
            if line.channel is None and not line.from_holder
            else None
        )
        place = (line.spool_id, channel)
        is_joined = (
            channel is not None
            and place not in taken
            and (place in arriving or (line.spool_id, None) in arriving)
        )
        found.append(replace(line, channel=channel) if is_joined else line)

    return found


def _slot_when_named(attempt: AttemptUsage, spool_id: UUID | None) -> int | None:
    """The number of the only slot that it was in. None: it was in none, in several, or in the
    place outside the feeder."""
    places = frozenset() if spool_id is None else places_when_named(attempt, spool_id)

    if len(places) != 1:
        return None

    [(slot_kind, channel)] = places

    return channel if slot_kind is SlotKind.FEEDER else None


def _on_other_spool(line: UsageLine, spool_id: UUID, *, is_unclear: bool) -> UsageLine:
    """What came off after a weighing is about the old spool. Of the new one nobody knows it."""
    if line.grams is None:
        return _open_line(replace(line, spool_id=spool_id), _known_part(line))

    return replace(line, spool_id=spool_id, after_weigh_in_g=None, part_after_unknown=is_unclear)


def _joined(
    same: UsageLine, moved: UsageLine, *, is_unclear: bool, measured_g: Decimal | None
) -> UsageLine:
    """Two lines about one spool and colour. Known grams stay, also beside unknown ones.

    ``measured_g``: what the first weighing after the print says that these two took. When that is
    what is known, nothing else came off, whatever the open line was about.
    """
    known_g = _known_part(same) + _known_part(moved)
    # Where the grams come from is said by the line that has them.
    told = moved if _known_part(moved) or not _known_part(same) else same
    joined = replace(told, waste_missing=same.waste_missing or moved.waste_missing)
    is_open = same.grams is None or moved.grams is None

    if is_open and known_g != measured_g:
        return _open_line(joined, known_g)

    return replace(joined, grams=known_g, after_weigh_in_g=None, part_after_unknown=is_unclear)


def _known_part(line: UsageLine) -> Decimal:
    known_g = line.after_weigh_in_g if line.grams is None else line.grams

    return known_g or _ZERO


def _open_line(line: UsageLine, known_g: Decimal) -> UsageLine:
    """ "At least" what is known; without that only "Don't know yet"."""
    return replace(
        line,
        grams=None,
        after_weigh_in_g=known_g or None,
        part_after_unknown=known_g > 0,
    )


def _place(line: UsageLine) -> tuple[UUID | None, int | None]:
    return line.spool_id, line.channel

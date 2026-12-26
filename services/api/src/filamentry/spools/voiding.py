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
from filamentry.spools.contracts import AttemptTimes, Settlement, SettlementResult, UsageLine
from filamentry.spools.free_filament_order import Order
from filamentry.spools.models import AttemptUsage
from filamentry.spools.placement import Placement, load_placement
from filamentry.spools.print_contracts import SpoolChange, UsageMove, VoidedUsage, VoidReason
from filamentry.spools.reservation_rows import lock_runs
from filamentry.spools.run_links import lock_for_settlements
from filamentry.spools.settlement_history import left_on
from filamentry.spools.settlement_result import describe_settlement
from filamentry.spools.settlements import add_number, as_usage, replace_lines, settle_now
from filamentry.spools.stock import lock_spools, mark_stock_changed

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
    lock_spools(session, used | run_spools)
    before = left_on(session, used)

    replace_lines(session, lines, add_number(session, attempt, void_reason=because))
    run_outcomes.reopen_reservations(session, attempt)
    mark_stock_changed(session, used | run_spools)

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


def move_usage(
    session: Session, actor: Actor, moves: Sequence[UsageMove], request_key: str
) -> list[SettlementResult]:
    """Confirmed prints were charged to the wrong spool: all of them move, or none (H33.7).

    A line with unknown grams moves along and stays unknown. One history entry per print. Raises
    ConflictError: ``settlement_outdated`` when a print was corrected since, ``nothing_to_move``
    when it has no filament of that spool.
    """
    in_order = sorted(moves, key=lambda move: move.attempt_id)
    changed = False

    def move_once() -> _MovedReceipt:
        nonlocal changed
        _move_all(session, actor, in_order)
        changed = True

        return _MovedReceipt()

    with session.begin_nested():
        run_once(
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
                    ]
                    for move in in_order
                ]
            },
            result_type=_MovedReceipt,
            operation=move_once,
        )

    return [describe_settlement(session, move.attempt_id, changed) for move in in_order]


def _move_all(session: Session, actor: Actor, moves: Sequence[UsageMove]) -> None:
    # Prints, then plan runs, then spools: the same order as everywhere.
    attempts = {move.attempt_id: lock_attempt(session, move.attempt_id) for move in moves}
    lock_for_settlements(
        session,
        [one.planned_run_id for one in attempts.values() if one.planned_run_id is not None],
        [spool_id for move in moves for spool_id in (move.from_spool_id, move.to_spool_id)],
    )

    for move in moves:
        attempt = attempts[move.attempt_id]
        placement = load_placement(session, attempt, [move.to_spool_id])
        settle_now(
            session,
            actor,
            Settlement(
                attempt_id=attempt.attempt_id,
                planned_run_id=None,
                times=AttemptTimes(attempt.started_at, attempt.ended_after, attempt.effective_at),
                lines=_moved_lines(session, attempt, move, placement),
                request_key="",
                corrects=move.settlement_number,
                simulated=attempt.simulated,
            ),
            is_answer=False,
        )


def _moved_lines(
    session: Session, attempt: AttemptUsage, move: UsageMove, placement: Placement
) -> tuple[UsageLine, ...]:
    lines = [as_usage(line) for line in active_lines(session, attempt.attempt_id)]
    staying = [line for line in lines if line.spool_id != move.from_spool_id]
    moving = [line for line in lines if line.spool_id == move.from_spool_id]

    if not moving:
        raise ConflictError(
            "This print has no filament of that spool any more.", code="nothing_to_move"
        )

    # What came off after a weighing is about the other spool. Of the new one nobody knows it.
    is_unclear = placement.order_of(move.to_spool_id) is Order.AROUND_ANCHOR
    moved = [
        replace(
            line,
            spool_id=move.to_spool_id,
            after_weigh_in_g=None,
            part_after_unknown=is_unclear and line.grams is not None,
        )
        for line in moving
    ]

    for line in moved:
        same = next(
            (one for one in staying if _place(one) == _place(line)),
            None,
        )

        if same is None:
            staying.append(line)
            continue

        is_unknown = same.grams is None or line.grams is None
        total_g = None if is_unknown else (same.grams or _ZERO) + (line.grams or _ZERO)
        staying[staying.index(same)] = replace(
            line,
            grams=total_g,
            part_after_unknown=is_unclear and total_g is not None,
            waste_missing=same.waste_missing or line.waste_missing,
        )

    return tuple(staying)


def _place(line: UsageLine) -> tuple[UUID | None, int | None]:
    return line.spool_id, line.channel

"""Everything that holds filament on a spool, and whether it still counts.

Part of the rule in ``free_filament``.
"""

from decimal import Decimal

from filamentry.spools.free_filament_order import JudgedPrint
from filamentry.spools.free_filament_types import (
    HeldAs,
    Hold,
    HoldPhase,
    LinkedEstimate,
    PlannedHold,
    PrintOnSpool,
    SpoolFacts,
)

RESERVED = (HeldAs.RESERVATION, HeldAs.LINKED_ESTIMATE)


def list_holds(spool: SpoolFacts, prints: list[JudgedPrint]) -> tuple[Hold, ...]:
    judged_by_id = {judged.on_spool.print_id: judged for judged in prints}
    holds: list[Hold] = []

    for planned in spool.planned:
        judged = None if planned.print_id is None else judged_by_id.get(planned.print_id)

        if judged is None or judged.still_reserves(planned.channel):
            holds.append(_reservation_hold(planned, judged))

    for judged in prints:
        reservations = [
            planned for planned in spool.planned if planned.print_id == judged.on_spool.print_id
        ]
        holds.extend(_print_holds(judged, reservations))

    return tuple(sorted(holds, key=_hold_order))


def _reservation_hold(planned: PlannedHold, judged: JudgedPrint | None) -> Hold:
    if judged is not None:
        phase = judged.phase
    elif planned.print_id is not None:
        phase = HoldPhase.ON_ANOTHER_SPOOL
    else:
        phase = HoldPhase.PLANNED

    return Hold(
        held_as=HeldAs.RESERVATION,
        phase=phase,
        label=planned.label,
        grams=planned.reserved_g,
        estimate_g=planned.estimate_g,
        print_id=planned.print_id,
        planned_run_id=planned.planned_run_id,
        channel=planned.channel,
        counts=judged is None or not judged.is_in_anchor,
        waste_missing=planned.waste_missing,
    )


def _print_holds(judged: JudgedPrint, reservations: list[PlannedHold]) -> list[Hold]:
    """What the print holds beside the reservations of its plate on this spool."""
    on_spool = judged.on_spool

    if judged.is_settled:
        if judged.unsplit_g == 0:
            return []

        return [
            Hold(
                held_as=HeldAs.UNSPLIT_TOTAL,
                phase=HoldPhase.CONFIRMED,
                label=on_spool.label,
                grams=judged.unsplit_g,
                print_id=on_spool.print_id,
            )
        ]

    estimates = _estimates_to_hold(on_spool, reservations)
    holds = [
        Hold(
            held_as=HeldAs.LINKED_ESTIMATE,
            phase=judged.phase,
            label=on_spool.label,
            grams=estimate.reserved_g,
            estimate_g=estimate.estimate_g,
            print_id=on_spool.print_id,
            channel=estimate.channel,
            counts=not judged.is_in_anchor,
            waste_missing=estimate.waste_missing,
        )
        for estimate in estimates
        if judged.still_reserves(estimate.channel)
    ]

    # An amount that turns out to be missing holds the whole spool, never nothing.
    has_amount = on_spool.is_estimated and on_spool.is_certain and bool(estimates or reservations)

    if judged.grams_unknown or not (has_amount or judged.is_in_anchor):
        holds.append(
            Hold(
                held_as=HeldAs.WHOLE_SPOOL,
                phase=judged.phase,
                label=on_spool.label,
                grams=None,
                print_id=on_spool.print_id,
                is_certain=on_spool.is_certain,
            )
        )

    return holds


def _estimates_to_hold(
    on_spool: PrintOnSpool, reservations: list[PlannedHold]
) -> list[LinkedEstimate]:
    """Not for a colour that the plate already reserved here: that reservation is its hold."""
    # An estimate says nothing about a spool that the print only may have used.
    if not (on_spool.is_estimated and on_spool.is_certain):
        return []

    reserved_channels = {planned.channel for planned in reservations}

    return [
        estimate for estimate in on_spool.estimates if estimate.channel not in reserved_channels
    ]


def _hold_order(hold: Hold) -> tuple[str, str, str, str, int, Decimal, Decimal]:
    """A fixed order, so the answer never depends on the order of the facts."""
    return (
        hold.label or "",
        str(hold.print_id),
        str(hold.planned_run_id),
        hold.held_as,
        -1 if hold.channel is None else hold.channel,
        hold.grams or Decimal(0),
        hold.estimate_g or Decimal(0),
    )

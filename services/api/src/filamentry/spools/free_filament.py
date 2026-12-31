"""The one rule for free filament: what is held on a spool, by what, and what is left over.

Pure: no database and no clock. Nothing here is stored. Every hold follows from the history each
time it is read, so undoing a weighing or a confirmation brings a hold back by itself.

The heart of it is comparing every print with the anchor, the last absolute amount. Confirming a
print frees a spool only when it is known what came off **after** that anchor:

| Known about the print        | Net          | New plates                       |
| ---------------------------- | ------------ | -------------------------------- |
| the part after the anchor    | exact        | net less the other reservations  |
| only its total               | at most      | also less that whole total       |
| nothing                      | at most      | nothing                          |

To see what a save would do, ask again with ``with_print`` or ``confirmed_on_other_spools``.
"""

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal
from uuid import UUID

from filamentry.spools.free_filament_holds import RESERVED, list_holds
from filamentry.spools.free_filament_order import JudgedPrint, comes_after, judge, total_grams
from filamentry.spools.free_filament_types import (
    AmountCertainty,
    Anchor,
    AnchorKind,
    Change,
    FreeFilament,
    FreeUnknownUntil,
    HeldAs,
    Hold,
    HoldPhase,
    PrintOnSpool,
    SpoolFacts,
    UsedStretch,
)

ZERO = Decimal(0)
OLD_READING_AFTER = timedelta(days=30)


def what_is_free(
    spool: SpoolFacts, *, now: datetime, old_after: timedelta = OLD_READING_AFTER
) -> FreeFilament:
    prints = [judge(on_spool, spool.anchor) for on_spool in spool.prints]
    holds = list_holds(spool, prints)
    amount = _work_out_amount(spool, prints, now=now, old_after=old_after)

    reserved_holds = [hold for hold in holds if hold.held_as in RESERVED]
    counting = [hold for hold in reserved_holds if hold.counts]
    reserved_g = total_grams(hold.grams for hold in counting)

    free_g: Decimal | None = None
    free_unknown_until: FreeUnknownUntil | None = None
    new_plates_g: Decimal | None = None
    short_g: Decimal | None = None
    expected_left_g: Decimal | None = None
    estimated_use_g: Decimal | None = None
    extra_held_g: Decimal | None = None

    if amount.net_g is not None:
        available_g = max(amount.net_g, ZERO)
        unknown_until = _free_unknown_until(prints, holds)

        # Of an empty spool it is known that nothing is free, whatever its prints took.
        free_unknown_until = unknown_until if available_g > 0 else None
        free_g = None if free_unknown_until else max(available_g - reserved_g, ZERO)

        new_plates_g = _for_new_plates(available_g - reserved_g, holds)
        short_g = _short(available_g, counting, prints)

        if amount.certainty != AmountCertainty.PROBABLY_EMPTY and unknown_until is None:
            estimated_use_g = total_grams(hold.estimate_g for hold in counting)
            extra_held_g = reserved_g - estimated_use_g
            expected_left_g = amount.net_g - estimated_use_g

    takes_unknown_amount = any(hold.grams is None for hold in holds)

    return FreeFilament(
        certainty=amount.certainty,
        net_g=amount.net_g,
        is_upper_bound=amount.is_upper_bound,
        estimated_since_g=amount.estimated_since_g,
        reserved_g=reserved_g,
        listed_g=total_grams(hold.grams for hold in reserved_holds),
        holds=holds,
        free_g=free_g,
        free_unknown_until=free_unknown_until,
        new_plates_g=new_plates_g,
        short_g=short_g,
        short_is_at_least=bool(short_g) and (amount.is_upper_bound or takes_unknown_amount),
        expected_left_g=expected_left_g,
        amount_misses_waste=amount.misses_waste,
        reserved_misses_waste=any(hold.waste_missing for hold in counting),
        prints_miss_waste=_prints_miss_waste(spool, prints, counting),
        estimated_use_g=estimated_use_g,
        extra_held_g=extra_held_g,
        uncounted_weighing_is_reason=amount.certainty == AmountCertainty.AT_MOST
        and _is_only_an_uncounted_weighing(prints, spool.anchor),
    )


def _prints_miss_waste(spool: SpoolFacts, prints: list[JudgedPrint], counting: list[Hold]) -> bool:
    """Whether a print since the anchor uses, or was confirmed with, an estimate without waste."""
    on_spool = {known.print_id for known in spool.prints}
    is_held = any(hold.waste_missing and hold.print_id in on_spool for hold in counting)

    return is_held or any(
        stretch.is_estimate and stretch.waste_missing
        for judged in prints
        for stretch in (*judged.came_off, *judged.unsplit)
    )


# --- What saving a print would do ---------------------------------------------------------------


def with_print(spool: SpoolFacts, on_spool: PrintOnSpool) -> SpoolFacts:
    """The spool with this version of the print: confirmed, corrected, or open again.

    Correcting known grams to "Don't know yet" doesn't bring the reservation back; opening the
    print again (``used`` None) does.

    The reservations of the print's plate are found by ``PlannedHold.print_id``. For a print that
    is being logged by hand or linked to a plate, set that ID on them first; otherwise the plate
    still counts as planned, on top of the grams that came off.
    """
    others = tuple(known for known in spool.prints if known.print_id != on_spool.print_id)
    earlier = next((known for known in spool.prints if known.print_id == on_spool.print_id), None)

    if earlier is not None:
        on_spool = _keep_reservations_ended(judge(earlier, spool.anchor), on_spool)

    return replace(spool, prints=(*others, on_spool))


def _keep_reservations_ended(earlier: JudgedPrint, corrected: PrintOnSpool) -> PrintOnSpool:
    if earlier.on_spool.used is None or corrected.used is None:
        return corrected

    # A line that was already unknown stays as it was: only a later weighing may have settled it,
    # and undoing that weighing brings its reservation back.
    unchanged = earlier.on_spool.used

    return replace(
        corrected,
        used=tuple(
            replace(stretch, reservation_ended=True)
            if stretch.grams is None
            and stretch not in unchanged
            and not earlier.still_reserves(stretch.channel)
            else stretch
            for stretch in corrected.used
        ),
    )


def confirmed_on_other_spools(spool: SpoolFacts, print_id: UUID) -> SpoolFacts:
    """The print was confirmed and did not use this spool: its reservation here ends too."""
    return replace(
        spool,
        planned=tuple(planned for planned in spool.planned if planned.print_id != print_id),
        prints=tuple(known for known in spool.prints if known.print_id != print_id),
    )


# --- The amount ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Amount:
    net_g: Decimal | None
    certainty: AmountCertainty
    is_upper_bound: bool
    estimated_since_g: Decimal
    misses_waste: bool


def _work_out_amount(
    spool: SpoolFacts, prints: list[JudgedPrint], *, now: datetime, old_after: timedelta
) -> _Amount:
    anchor = spool.anchor

    if anchor is None:
        return _Amount(None, AmountCertainty.UNKNOWN, False, ZERO, False)

    changes = [change for change in spool.changes if comes_after(change, anchor)]
    came_off = [stretch for judged in prints for stretch in judged.came_off]
    estimates = [stretch for stretch in came_off if stretch.is_estimate and stretch.grams]

    net_g = (
        anchor.net_g
        + total_grams(change.grams for change in changes)
        - total_grams(stretch.grams for stretch in came_off)
    )
    is_upper_bound = any(_makes_upper_bound(judged, anchor) for judged in prints)
    estimated_since_g = total_grams(stretch.grams for stretch in estimates)

    if net_g <= 0 and not _was_entered_as_empty(anchor, changes, came_off):
        certainty = AmountCertainty.PROBABLY_EMPTY
    elif is_upper_bound:
        certainty = AmountCertainty.AT_MOST
    elif anchor.kind == AnchorKind.ROUGH:
        certainty = AmountCertainty.ROUGH
    elif now - anchor.read_at > old_after:
        certainty = AmountCertainty.OLD_READING
    elif estimated_since_g > 0:
        certainty = AmountCertainty.ESTIMATED
    else:
        certainty = AmountCertainty.MEASURED

    return _Amount(
        net_g=net_g,
        certainty=certainty,
        is_upper_bound=is_upper_bound,
        estimated_since_g=estimated_since_g,
        misses_waste=any(stretch.waste_missing for stretch in estimates),
    )


def _makes_upper_bound(judged: JudgedPrint, anchor: Anchor) -> bool:
    """A print that simply runs doesn't: the owner knows that its filament still has to come off."""
    return _took_an_unknown_part(judged) or _order_was_unclear(judged, anchor)


def _took_an_unknown_part(judged: JudgedPrint) -> bool:
    return judged.weighed_during or judged.grams_unknown or judged.unsplit_g > 0


def _order_was_unclear(judged: JudgedPrint, anchor: Anchor) -> bool:
    """A newer weighing waits outside the count, and this print is why."""
    uncounted_at = judged.on_spool.uncounted_weighing_at

    return (
        uncounted_at is not None
        and uncounted_at >= anchor.read_at
        and judged.is_unconfirmed
        and not judged.is_in_anchor
    )


def _is_only_an_uncounted_weighing(prints: list[JudgedPrint], anchor: Anchor | None) -> bool:
    if anchor is None or any(_took_an_unknown_part(judged) for judged in prints):
        return False

    return any(_order_was_unclear(judged, anchor) for judged in prints)


def _was_entered_as_empty(
    anchor: Anchor, changes: list[Change], came_off: list[UsedStretch]
) -> bool:
    something_changed = any(change.grams for change in changes) or any(
        stretch.grams for stretch in came_off
    )

    return anchor.net_g == 0 and not something_changed


# --- What is left over --------------------------------------------------------------------------


def _free_unknown_until(
    prints: list[JudgedPrint], holds: tuple[Hold, ...]
) -> FreeUnknownUntil | None:
    """When the free grams can be told again; the moment that comes last goes first.

    A weighing during a print with a reservation already saw a part of what is reserved, so taking
    the whole reservation off again would report too little.
    """
    prints_with_reserve = {hold.print_id for hold in holds if hold.held_as in RESERVED}
    phases = {
        judged.phase
        for judged in prints
        if judged.weighed_during and judged.on_spool.print_id in prints_with_reserve
    }

    if HoldPhase.RUNNING in phases:
        return FreeUnknownUntil.PRINT_ENDS

    if any(judged.on_spool.unallocated and not judged.is_in_anchor for judged in prints):
        return FreeUnknownUntil.WEIGHED

    if any(judged.grams_unknown or judged.unsplit_g > 0 for judged in prints):
        return FreeUnknownUntil.WEIGHED

    return FreeUnknownUntil.PRINT_CONFIRMED if phases else None


def _for_new_plates(left_after_reserved_g: Decimal, holds: tuple[Hold, ...]) -> Decimal:
    if any(hold.held_as == HeldAs.WHOLE_SPOOL for hold in holds):
        return ZERO

    unsplit_g = total_grams(hold.grams for hold in holds if hold.held_as == HeldAs.UNSPLIT_TOTAL)

    return max(left_after_reserved_g - unsplit_g, ZERO)


def _short(available_g: Decimal, counting: list[Hold], prints: list[JudgedPrint]) -> Decimal:
    """Compared with the other reservations only, once a print took an unknown part of its own."""
    partly_used = {
        judged.on_spool.print_id
        for judged in prints
        if judged.weighed_during or judged.grams_unknown
    }
    needed_g = total_grams(hold.grams for hold in counting if hold.print_id not in partly_used)

    return max(needed_g - available_g, ZERO)

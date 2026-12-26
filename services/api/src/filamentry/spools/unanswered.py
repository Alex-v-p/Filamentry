"""The lines that the result form asks for and that a confirmation left out."""

from collections.abc import Collection, Sequence

from sqlalchemy.orm import Session

from filamentry.core.signals import Provenance
from filamentry.spools.contracts import UsageLine
from filamentry.spools.models import AttemptUsage
from filamentry.spools.print_contracts import PrintUse
from filamentry.spools.print_rows import load_prints, stretch_of, uses_of
from filamentry.spools.print_spools import UseOfSpools, certain_spools


def with_open_lines(
    session: Session, attempt: AttemptUsage, lines: Sequence[UsageLine]
) -> tuple[UsageLine, ...]:
    """Adds "Unknown spool" without grams where the owner said nothing about it.

    For the whole print or a part of it nobody knows what was in a slot that it used. Leaving that
    out isn't the same as 0 g, so the other spools stay held (D4, "Unknown spool" and "Spool changed
    in the middle of a print"). When the printer named no slot, nothing is added.
    """
    session.flush()
    rows = load_prints(session, [AttemptUsage.attempt_id == attempt.attempt_id])

    if attempt.uses is None:
        return tuple(lines)

    slots, stock = rows.slots_of(attempt), rows.stock_for(attempt)
    found = [
        (use, certain_spools(use, stretch_of(attempt), slots, stock)) for use in uses_of(attempt)
    ]
    unanswered = unanswered_uses(found, lines)

    return (
        *lines,
        *(
            UsageLine(None, use.channel, None, Provenance.MANUAL)
            for place, (use, _) in enumerate(found)
            if use.slot_kind is not None and place in unanswered
        ),
    )


def without_open_lines(lines: Collection[UsageLine]) -> set[UsageLine]:
    return {line for line in lines if line.spool_id is not None or line.grams is not None}


def unanswered_uses(
    found: Sequence[tuple[PrintUse, UseOfSpools]], lines: Sequence[UsageLine]
) -> set[int]:
    """The places in ``found`` of the filaments with an unknown spool that no line is about.

    A line answers with "Unknown spool", or with the spool that the owner chose. One that names a
    slot is about that slot. The spool holder has no number, so a line with another number can be
    about it. A spool without a slot answers for one filament, never for all of them.
    """
    # "Unknown spool" without a slot can be any of them, and 0 g says that there was no other spool.
    if any(line.spool_id is None and line.channel is None for line in lines):
        return set()

    in_any_slot = {spool.spool_id for _, of_use in found for spool in of_use.spools}
    gaps = {place: found[place] for place in range(len(found)) if found[place][1].has_gap}
    numbers = {use.channel for use, _ in gaps.values()} - {None}
    unanswered = [
        place
        for place, (use, of_use) in gaps.items()
        if use.channel is None or not _names_its_spool(use, of_use, lines)
    ]
    spare = [
        line for line in lines if line.channel not in numbers and line.spool_id not in in_any_slot
    ]

    # Those with a number first: they can only be about a filament without one.
    for line in sorted(spare, key=lambda one: one.channel is None):
        answered = next(
            (
                place
                for place in unanswered
                if line.channel is None or found[place][0].channel is None
            ),
            None,
        )

        if answered is not None:
            unanswered.remove(answered)

    return set(unanswered)


def _names_its_spool(use: PrintUse, of_use: UseOfSpools, lines: Sequence[UsageLine]) -> bool:
    """The spool of another slot can be the unknown one too, when its line names this slot."""
    in_this_slot = {spool.spool_id for spool in of_use.spools}

    return any(line.channel == use.channel and line.spool_id not in in_this_slot for line in lines)

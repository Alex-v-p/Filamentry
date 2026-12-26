"""The lines that the result form asks for and that a confirmation left out."""

from collections.abc import Collection, Sequence
from uuid import UUID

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
    in the middle of a print"). When the printer named no slot, any line can be about the filament.
    """
    session.flush()
    rows = load_prints(session, [AttemptUsage.attempt_id == attempt.attempt_id])

    if attempt.uses is None:
        return tuple(lines)

    slots, stock = rows.slots_of(attempt), rows.stock_for(attempt)
    found = [
        (use, certain_spools(use, stretch_of(attempt), slots, stock)) for use in uses_of(attempt)
    ]
    in_any_slot = {spool.spool_id for _, of_use in found for spool in of_use.spools}

    return (
        *lines,
        *(
            _open_line(use)
            for use, of_use in found
            if use.slot_kind is not None
            and of_use.has_gap
            and not _is_answered(use, of_use, lines, in_any_slot)
        ),
    )


def without_open_lines(lines: Collection[UsageLine]) -> set[UsageLine]:
    return {line for line in lines if line.spool_id is not None or line.grams is not None}


def _open_line(use: PrintUse) -> UsageLine:
    return UsageLine(None, use.channel, None, Provenance.MANUAL)


def _is_answered(
    use: PrintUse,
    of_use: UseOfSpools,
    lines: Sequence[UsageLine],
    in_any_slot: Collection[UUID],
) -> bool:
    """With a line for "Unknown spool", or with the spool that the owner chose for it.

    The spool of another slot can be that one too, but only when its line names this slot. The
    spool holder has no number to name, so every line can be about it.
    """
    is_holder = use.channel is None
    in_this_slot = {spool.spool_id for spool in of_use.spools}

    return any(
        line.spool_id not in (in_any_slot if is_holder or line.channel is None else in_this_slot)
        for line in lines
        if is_holder or line.channel in (None, use.channel)
    )

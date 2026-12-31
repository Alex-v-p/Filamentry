"""Which spools a print holds without a confirmed line for them. Pure.

Of an unconfirmed print those are all its spools. A confirmed one can turn out to have had another
spool, or an unknown one, in its slot; that opens a line, and holds what it may be.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace

from filamentry.spools.contracts import SlotKind
from filamentry.spools.forms_shown import is_gap_answered, slot_line_ids, uncertain_line_ids
from filamentry.spools.logged_uses import Filament
from filamentry.spools.models import AttemptUsage, SettlementLine
from filamentry.spools.print_contracts import PrintUse
from filamentry.spools.print_rows import PrintRows, stretch_of, uses_of
from filamentry.spools.print_spools import SpoolInPrint, certain_spools, possible_spools


@dataclass(frozen=True)
class OpenUse:
    """A spool that a print holds without a confirmed line for it.

    ``is_unknown_use``: the print is confirmed and this spool turned out to have joined it, so it
    counts as "Don't know yet".
    """

    spool: SpoolInPrint
    is_unknown_use: bool = False


def open_uses(
    rows: PrintRows, attempt: AttemptUsage, *, for_measurement: bool = False
) -> list[OpenUse]:
    """The spools it holds beside those of its confirmed lines."""
    reported = uses_of(attempt)
    if attempt.is_removed or (
        not for_measurement and any(use.unassigned_manual for use in reported)
    ):
        return []

    lines = rows.lines.get(attempt.attempt_id, [])

    # Hand logs identify spools only by an owner's choice. This also applies to
    # already stored logs. Keep actual swaps on a named line independently.
    manual = any(use.known_when_named is not None for use in reported)
    if (
        manual
        and not for_measurement
        and not (
            any(line.spool_id for line in lines)
            if attempt.is_settled
            else any(use.chosen_spool_id for use in reported)
        )
    ):
        return []

    if attempt.is_settled:
        return [
            *_joined_later(rows, attempt, lines),
            *_for_unknown_spools(rows, attempt, lines, for_measurement=for_measurement),
        ]

    if attempt.uses is None:
        return []

    slots, stock = rows.slots_of(attempt), rows.stock_for(attempt)
    stretch = stretch_of(attempt)
    found = rows.filaments_of(attempt)
    certain = [spool for _, of_use in found for spool in of_use.spools]
    known = {spool.spool_id for spool in certain}
    holder_gap = manual and _named_slot_gap(rows, attempt, None)
    possible = [
        spool
        for use, of_use in found
        if of_use.has_gap
        and (
            for_measurement
            or not manual
            or use.slot_kind is not None
            or (holder_gap and use.channel is None)
        )
        for spool in possible_spools(
            use, stretch, slots, stock, besides=known, began_at=of_use.gap_began_at
        )
    ]

    covered = {key for use in rows.uses_of(attempt) for key in use.covered_by_other}
    return [OpenUse(spool) for spool in (*certain, *possible) if spool.spool_id not in covered]


def _named_slot_gap(rows: PrintRows, attempt: AttemptUsage, channel: int | None) -> bool:
    """An explicit unknown on the same slot as a named spool can answer a real gap."""
    named = {use.chosen_spool_id for use in uses_of(attempt) if use.chosen_spool_id}
    if not named:
        return False
    slot = certain_spools(
        PrintUse(
            slot_kind=SlotKind.EXTERNAL if channel is None else SlotKind.FEEDER, channel=channel
        ),
        stretch_of(attempt),
        rows.slots_of(attempt),
        rows.stock_for(attempt),
    )
    return slot.has_gap and any(spool.spool_id in named for spool in slot.spools)


def names_its_spool(attempt: AttemptUsage, use: PrintUse) -> bool:
    """Whether the owner named the spool of this slot, in a confirmed print that was logged by hand.

    A slot that turns out to have become unknown then brings no "Unknown spool": only a line that
    says so is about one (D4, "Spool changed in the middle of a print").
    """
    return attempt.is_settled and use.slot_kind is not None and use.known_when_named is not None


def _joined_later(
    rows: PrintRows, attempt: AttemptUsage, lines: Sequence[SettlementLine]
) -> list[OpenUse]:
    """Spools put in a used slot during the print, for which nothing was confirmed."""
    if attempt.uses is None:
        return []

    named = {line.spool_id for line in lines}

    return [
        OpenUse(spool, is_unknown_use=True)
        for use, of_use in rows.filaments_of(attempt)
        if use.slot_kind is not None and use.chosen_spool_id is None
        for spool in of_use.spools
        if (spool.joined_during or spool.spool_id in of_use.unanswered_swaps)
        and spool.spool_id not in named
    ]


def open_gaps(rows: PrintRows, attempt: AttemptUsage) -> list[Filament]:
    """The filaments of a confirmed print whose slot turned out to have become unknown during it.

    Like a spool that joined later, but nobody can name it. Not when a line is about that unknown
    spool, or when a form of the owner had an answer for it (D4, "Slots"; D6, routes 37 and 44).
    """
    if attempt.uses is None or attempt.is_removed or not attempt.is_settled:
        return []

    lines = rows.lines.get(attempt.attempt_id, [])
    with_unknown_line = {line.channel for line in lines if line.spool_id is None}
    settlements = rows.settlements.get(attempt.attempt_id, [])
    has_form = any(row.forms_shown for row in settlements)
    found = []

    for use, of_use in rows.filaments_of(attempt):
        if use.slot_kind is None or use.chosen_spool_id is not None:
            continue

        if names_its_spool(attempt, use):
            continue

        if not of_use.has_gap_since or with_unknown_line & {None, use.channel}:
            continue

        if has_form:
            is_answered = is_gap_answered(settlements, (use.slot_kind, use.channel))
        else:
            # Only the lines are known. A spool that wasn't in this slot, as far as anybody knew,
            # says which one the unknown spool was.
            in_slot = {spool.spool_id for spool in of_use.spools}
            is_answered = any(
                line.channel == use.channel and line.spool_id not in in_slot for line in lines
            )

        if not is_answered:
            found.append((use, of_use))

    return found


def _for_unknown_spools(
    rows: PrintRows,
    attempt: AttemptUsage,
    lines: Sequence[SettlementLine],
    *,
    for_measurement: bool,
) -> list[OpenUse]:
    """Confirmed without knowing the spool, or its slot became unknown: each that it may be stays
    held.

    Also every spool that was in the slot during the print, whatever its colour and wherever it is
    by now (D4, "Slots").
    """
    named = {line.spool_id for line in lines if line.spool_id is not None}
    filaments = rows.filaments_of(attempt, for_unknown_spools=True)
    stretch, slots, stock = stretch_of(attempt), rows.slots_of(attempt), rows.stock_for(attempt)
    unknown = open_gaps(rows, attempt)

    # A missing answer about a real slot change is evidence about the named
    # spool's slot. A separate anonymous hand-entered line supplies no such evidence.
    settlements = rows.settlements.get(attempt.attempt_id, [])
    slot_lines = slot_line_ids(settlements) | uncertain_line_ids(settlements)
    manual = any(use.known_when_named is not None for use in uses_of(attempt))
    for line in lines:
        if line.spool_id is None and line.grams != 0:
            if (
                manual
                and not for_measurement
                and line.id not in slot_lines
                and not _named_slot_gap(rows, attempt, line.channel)
                and not any(
                    place["slot_kind"] is not None
                    and place["channel"] == line.channel
                    and place["spool_id"] is None
                    and not place["is_answered"]
                    for row in settlements
                    for form in row.forms_shown
                    for place in form
                )
            ):
                continue
            # Without the slot of this line, it may be any of the filaments.
            of_line = [
                (use, of_use)
                for use, of_use in filaments
                if line.channel is None or use.channel == line.channel
            ]
            unknown += of_line or [(PrintUse(), certain_spools(PrintUse(), stretch, slots, stock))]

    found: list[SpoolInPrint] = []

    for use, of_use in unknown:
        were_in_slot = [
            replace(spool, is_certain=False, estimate_g=None)
            for spool in of_use.spools
            if spool.spool_id not in named
        ]
        besides = named | {spool.spool_id for spool in were_in_slot}
        began_at = of_use.gap_began_at if of_use.has_gap else stretch.began_at
        found += [
            *were_in_slot,
            *possible_spools(use, stretch, slots, stock, besides, began_at=began_at),
        ]

    return [OpenUse(spool) for spool in found]

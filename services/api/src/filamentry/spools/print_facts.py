"""One print and one spool, as the rule for free filament wants to hear about it. Pure."""

from collections import defaultdict
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from uuid import UUID

from filamentry.core.signals import Provenance
from filamentry.spools.administration import WeighedWhen
from filamentry.spools.contracts import ReservationState
from filamentry.spools.forms_shown import is_gap_answered
from filamentry.spools.free_filament_types import LinkedEstimate, PrintOnSpool, UsedStretch
from filamentry.spools.history_contracts import NotCountedReason
from filamentry.spools.margin import with_margin
from filamentry.spools.models import (
    AttemptUsage,
    LedgerEntry,
    ReservationRow,
    SettlementLine,
    WeighIn,
)
from filamentry.spools.print_contracts import PrintUse
from filamentry.spools.print_rows import PrintRows, later_parts, merged_records, stretch_of, uses_of
from filamentry.spools.print_spools import SpoolInPrint, certain_spools, possible_spools

# A weight, or grams the owner typed. All other usage is an estimate.
CONFIRMED_AMOUNTS = (Provenance.MEASURED, Provenance.MANUAL)


@dataclass(frozen=True)
class OpenUse:
    """A spool that a print holds without a confirmed line for it.

    ``is_unknown_use``: the print is confirmed and this spool turned out to have joined it, so it
    counts as "Don't know yet".
    """

    spool: SpoolInPrint
    is_unknown_use: bool = False


def open_uses(rows: PrintRows, attempt: AttemptUsage) -> list[OpenUse]:
    """The spools it holds beside those of its confirmed lines."""
    if attempt.is_removed:
        return []

    lines = rows.lines.get(attempt.attempt_id, [])

    if attempt.is_settled:
        return [*_joined_later(rows, attempt, lines), *_for_unknown_spools(rows, attempt, lines)]

    if attempt.uses is None:
        return []

    slots, stock = rows.slots_of(attempt), rows.stock_for(attempt)
    stretch = stretch_of(attempt)
    found = [(use, certain_spools(use, stretch, slots, stock)) for use in rows.uses_of(attempt)]
    certain = [spool for _, of_use in found for spool in of_use.spools]
    known = {spool.spool_id for spool in certain}
    possible = [
        spool
        for use, of_use in found
        if of_use.has_gap
        for spool in possible_spools(
            use, stretch, slots, stock, besides=known, began_at=of_use.gap_began_at
        )
    ]

    return [OpenUse(spool) for spool in (*certain, *possible)]


def _joined_later(
    rows: PrintRows, attempt: AttemptUsage, lines: Sequence[SettlementLine]
) -> list[OpenUse]:
    """Spools put in a used slot during the print, for which nothing was confirmed."""
    if attempt.uses is None:
        return []

    named = {line.spool_id for line in lines}

    return [
        OpenUse(spool, is_unknown_use=True)
        for use in rows.uses_of(attempt)
        if use.slot_kind is not None and use.chosen_spool_id is None
        for spool in certain_spools(
            use, stretch_of(attempt), rows.slots_of(attempt), rows.stock_for(attempt)
        ).spools
        if spool.joined_during and spool.spool_id not in named
    ]


def open_gaps(rows: PrintRows, attempt: AttemptUsage) -> list[PrintUse]:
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
    stretch, slots, stock = stretch_of(attempt), rows.slots_of(attempt), rows.stock_for(attempt)
    found = []

    for use in rows.uses_of(attempt):
        if use.slot_kind is None or use.chosen_spool_id is not None:
            continue

        of_use = certain_spools(use, stretch, slots, stock)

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
            found.append(use)

    return found


def _for_unknown_spools(
    rows: PrintRows, attempt: AttemptUsage, lines: Sequence[SettlementLine]
) -> list[OpenUse]:
    """Confirmed without knowing the spool, or its slot became unknown: each that it may be stays
    held.

    Also every spool that was in the slot during the print, whatever its colour and wherever it is
    by now (D4, "Slots").
    """
    named = {line.spool_id for line in lines if line.spool_id is not None}
    uses = rows.uses_of(attempt)
    stretch, slots, stock = stretch_of(attempt), rows.slots_of(attempt), rows.stock_for(attempt)
    unknown = open_gaps(rows, attempt)

    for line in lines:
        if line.spool_id is None and line.grams != 0:
            # Without the slot of this line, it may be any of the filaments.
            of_line = [use for use in uses if line.channel is None or use.channel == line.channel]
            unknown += of_line or [PrintUse()]

    found: list[SpoolInPrint] = []

    for use in unknown:
        of_use = certain_spools(use, stretch, slots, stock)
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


@dataclass(frozen=True)
class SpoolReadings:
    """The weigh-ins of one spool that matter for its prints. ``anchor``: the last that counts."""

    anchor: WeighIn | None
    uncounted: Sequence[WeighIn]


def prints_on_spool(
    rows: PrintRows,
    spool_id: UUID,
    uses: dict[UUID, list[OpenUse]],
    readings: SpoolReadings,
    holds: Sequence[ReservationRow],
) -> tuple[PrintOnSpool, ...]:
    """Every print that used, uses or may use this spool, each once."""
    prints: list[PrintOnSpool] = []
    plates: dict[UUID, list[ReservationRow]] = defaultdict(list)

    for hold in holds:
        plates[hold.planned_run_id].append(hold)

    for attempt in rows.attempts.values():
        lines = [
            line for line in rows.lines.get(attempt.attempt_id, []) if line.spool_id == spool_id
        ]
        reserved = plates.get(attempt.planned_run_id, []) if attempt.planned_run_id else []

        if lines:
            on_spool = _confirmed(rows, attempt, lines, reserved)
        elif found := uses.get(attempt.attempt_id):
            on_spool = _not_confirmed(attempt, found, reserved)
        else:
            continue

        prints.append(with_answers(on_spool, readings))

    told = {attempt.planned_run_id for attempt in rows.attempts.values()}
    prints += [
        with_answers(_ended_plate(reserved), readings)
        for run_id, reserved in plates.items()
        if run_id not in told and reserved[0].state == ReservationState.AWAITING_SETTLEMENT
    ]

    return tuple(prints)


def _confirmed(
    rows: PrintRows,
    attempt: AttemptUsage,
    lines: Sequence[SettlementLine],
    reserved: Sequence[ReservationRow],
) -> PrintOnSpool:
    estimates = _estimates_for(uses_of(attempt), {line.channel for line in lines}, reserved)
    used = tuple(
        stretch
        for line in lines
        for stretch in used_stretches(
            line,
            rows.entries.get(line.id, []),
            attempt.effective_at,
            reservation_ended=(line.attempt_id, line.spool_id, line.channel) in rows.ended_before,
        )
    )

    return PrintOnSpool(
        print_id=attempt.attempt_id,
        label=attempt.label,
        merged_ids=merged_records(attempt),
        later_part_ids=later_parts(attempt),
        began_at=earliest(line.began_at for line in lines),
        seen_running_until=attempt.ended_after,
        ended_by=attempt.effective_at,
        is_estimated=bool(estimates or reserved),
        estimates=estimates,
        used=used,
    )


def used_stretches(
    line: SettlementLine,
    entries: Sequence[LedgerEntry],
    ended_at: datetime | None,
    *,
    reservation_ended: bool = False,
) -> list[UsedStretch]:
    """What came off, and the part that nobody knows."""
    stretches = [
        UsedStretch(
            grams=-entry.grams,
            began_at=entry.began_at,
            ended_at=entry.occurred_at,
            is_estimate=Provenance(entry.provenance) not in CONFIRMED_AMOUNTS,
            waste_missing=line.waste_missing,
            channel=line.channel,
            follows_weighing=is_after_split(entry, line),
        )
        for entry in entries
    ]

    if line.grams is None:
        # With a known part after the weighing, only the part before it is unknown.
        unknown_until = line.split_at or ended_at
        stretches.append(
            UsedStretch(
                None,
                line.began_at,
                unknown_until,
                channel=line.channel,
                reservation_ended=reservation_ended,
            )
        )

    # 0 g is an answer too.
    return stretches or [
        UsedStretch(line.grams, line.began_at, ended_at, channel=line.channel),
    ]


def is_after_split(entry: LedgerEntry, line: SettlementLine) -> bool:
    """Whether these are the grams that came off after the weighing which divided the line."""
    return entry.began_at is not None and entry.began_at == line.split_at


def _estimates_for(
    uses: Iterable[PrintUse],
    channels: Collection[int | None],
    reserved: Sequence[ReservationRow],
) -> tuple[LinkedEstimate, ...]:
    """What the print's own estimate holds on its spool, unless its plate reserved there."""
    if reserved:
        return ()

    return tuple(
        LinkedEstimate(use.channel, with_margin(use.estimate_g), use.estimate_g, use.waste_missing)
        for use in uses
        if use.estimate_g is not None and use.channel in channels
    )


def _not_confirmed(
    attempt: AttemptUsage, found: Sequence[OpenUse], reserved: Sequence[ReservationRow]
) -> PrintOnSpool:
    certain = [one for one in found if one.spool.is_certain]
    counted = [one.spool for one in certain or found]
    unknown = tuple(
        UsedStretch(None, one.spool.began_at, attempt.effective_at, channel=one.spool.use.channel)
        for one in certain
        if one.is_unknown_use
    )
    estimated = [
        replace(spool.use, estimate_g=spool.estimate_g)
        for spool in counted
        if spool.estimate_g is not None
    ]
    # The plate reserved per filament. With more filaments on this spool than it reserved here, one
    # of them has no hold of its own.
    is_covered = not reserved or len(counted) <= len(reserved)
    is_open = not attempt.is_settled

    return PrintOnSpool(
        print_id=attempt.attempt_id,
        label=attempt.label,
        merged_ids=merged_records(attempt),
        later_part_ids=later_parts(attempt),
        began_at=earliest(spool.began_at for spool in counted),
        seen_running_until=last_seen_running(attempt),
        ended_by=attempt.reported_ended_by if is_open else attempt.effective_at,
        is_estimated=bool(certain) and is_covered and len(estimated) == len(counted),
        estimates=_estimates_for(estimated, {use.channel for use in estimated}, reserved),
        used=unknown or None,
        is_certain=bool(certain),
    )


def last_seen_running(attempt: AttemptUsage) -> datetime | None:
    """The last moment it was certainly running."""
    if attempt.is_settled:
        return attempt.ended_after

    seen = [
        moment
        for moment in (attempt.running_seen_at, attempt.reported_ended_after)
        if moment is not None
    ]

    return max(seen, default=None)


def _ended_plate(reserved: Sequence[ReservationRow]) -> PrintOnSpool:
    """A plate that ended, of which nothing more was told than its times."""
    first = reserved[0]

    return PrintOnSpool(
        print_id=first.planned_run_id,
        label=first.label,
        began_at=first.started_at,
        seen_running_until=first.ended_after,
        ended_by=first.ended_by,
        is_estimated=True,
    )


def with_answers(on_spool: PrintOnSpool, readings: SpoolReadings) -> PrintOnSpool:
    """Adds what the owner said about this print when weighing the spool."""
    anchor = readings.anchor
    unsure = [
        reading.measured_at
        for reading in readings.uncounted
        if reading.during_attempt_id in on_spool.record_ids
        and reading.why_not_counted is NotCountedReason.ORDER_UNKNOWN
    ]
    on_spool = replace(on_spool, uncounted_weighing_at=max(unsure, default=None))

    if anchor is None or anchor.during_attempt_id not in on_spool.record_ids:
        return on_spool

    if anchor.relation == WeighedWhen.BEFORE:
        # The first part had used filament by then, so only the times say how they lie.
        if anchor.during_attempt_id in on_spool.later_part_ids:
            return on_spool

        # Also when the start turns out to be earlier, or was never known.
        return _began(on_spool, lambda moment: _not_before(moment, anchor.place_at))

    if anchor.relation in (WeighedWhen.AFTER_START, WeighedWhen.AFTER_END):
        # Also when the owner only told later that this spool was in the slot. "After it ended" says
        # so too, for when the printer turns out to have been printing after it.
        on_spool = _began(on_spool, lambda moment: began_by(moment, anchor.place_at))

    if anchor.relation == WeighedWhen.AFTER_END:
        return replace(on_spool, said_ended_before=anchor.place_at)

    return on_spool


def _began(
    on_spool: PrintOnSpool, corrected: Callable[[datetime | None], datetime | None]
) -> PrintOnSpool:
    """The print on this spool with another start. The part of its use that is known to follow a
    weighing keeps its own."""
    used = tuple(
        stretch
        if stretch.follows_weighing
        else replace(stretch, began_at=corrected(stretch.began_at))
        for stretch in on_spool.used or ()
    )

    return replace(on_spool, began_at=corrected(on_spool.began_at), used=used or None)


def began_by(moment: datetime | None, place: datetime) -> datetime | None:
    """A start that surely lies before a weighing at ``place``. None: the start is unknown."""
    # The smallest step the database keeps.
    return None if moment is None else min(moment, place - timedelta(microseconds=1))


def _not_before(moment: datetime | None, place: datetime) -> datetime:
    return place if moment is None else max(moment, place)


def earliest(moments: Iterable[datetime | None]) -> datetime | None:
    """None when one of them is unknown."""
    known = list(moments)

    return None if None in known else min(moment for moment in known if moment is not None)

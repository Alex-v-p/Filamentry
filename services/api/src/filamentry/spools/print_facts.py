"""One print and one spool, as the rule for free filament wants to hear about it. Pure."""

from collections import defaultdict
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from uuid import UUID

from filamentry.core.signals import Provenance
from filamentry.spools.administration import WeighedWhen
from filamentry.spools.contracts import ReservationState
from filamentry.spools.forms_shown import PROVISIONAL_START_FACT
from filamentry.spools.free_filament_types import LinkedEstimate, PrintOnSpool, UsedStretch
from filamentry.spools.history_contracts import NotCountedReason
from filamentry.spools.logged_uses import Filament
from filamentry.spools.margin import SpareFilament, SpareWanted
from filamentry.spools.models import (
    AttemptUsage,
    LedgerEntry,
    ReservationRow,
    SettlementLine,
    SettlementRow,
    WeighIn,
)
from filamentry.spools.open_uses import OpenUse
from filamentry.spools.print_contracts import PrintUse
from filamentry.spools.print_rows import PrintRows, later_parts, merged_records, stretch_of
from filamentry.spools.print_spools import SpoolInPrint, certain_spools

# A weight, or grams the owner typed. All other usage is an estimate.
CONFIRMED_AMOUNTS = (Provenance.MEASURED, Provenance.MANUAL)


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
    spare: SpareWanted,
) -> tuple[PrintOnSpool, ...]:
    """Every print that used, uses or may use this spool, each once. ``spare``: what a linked
    estimate holds more than its grams."""
    prints: list[PrintOnSpool] = []
    plates: dict[UUID, list[ReservationRow]] = defaultdict(list)

    for hold in holds:
        plates[hold.planned_run_id].append(hold)

    for attempt in rows.attempts.values():
        lines = [
            line for line in rows.lines.get(attempt.attempt_id, []) if line.spool_id == spool_id
        ]
        reserved = plates.get(attempt.planned_run_id, []) if attempt.planned_run_id else []
        spare_of_print = spare.of_print(attempt.planned_run_id)

        if lines:
            on_spool = _confirmed(rows, attempt, lines, reserved, spare_of_print)
        elif found := uses.get(attempt.attempt_id):
            on_spool = _not_confirmed(attempt, found, reserved, spare_of_print)
            if attempt.is_settled and not on_spool.is_certain and not rows.before_quick(attempt):
                on_spool = replace(on_spool, unallocated=True)
        elif (
            not attempt.is_settled
            and attempt.reported_ended_by is None
            and any(
                reading.during_attempt_id == attempt.attempt_id
                and reading.why_not_counted is NotCountedReason.ORDER_UNKNOWN
                for reading in readings.uncounted
            )
        ):
            # An explicit weighing answer identifies this spool independently of
            # any reservation. Never spread its uncertainty to unnamed spools.
            on_spool = PrintOnSpool(
                print_id=attempt.attempt_id,
                label=attempt.label,
                merged_ids=merged_records(attempt),
                later_part_ids=later_parts(attempt),
                began_at=attempt.reported_started_at,
                seen_running_until=last_seen_running(attempt),
                ended_by=None,
                is_certain=False,
            )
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
    spare: SpareFilament,
) -> PrintOnSpool:
    filaments = rows.filaments_of(attempt)
    settlements = rows.settlements.get(attempt.attempt_id, [])
    starts = [spool_for_line(line, filaments, settlements) for line in lines]
    channels = {line.channel for line in lines}
    eligible = (
        use
        for line, spool in zip(lines, starts, strict=True)
        for use in _eligible_estimates(rows, attempt, line, spool, filaments)
    )
    estimates = _estimates_for(
        rows.uses_of(attempt) if rows.before_quick(attempt) else dict.fromkeys(eligible),
        channels,
        reserved,
        spare,
    )
    used = tuple(
        stretch
        for line, spool in zip(lines, starts, strict=True)
        for stretch in used_stretches(
            line,
            rows.entries.get(line.id, []),
            attempt.effective_at,
            reservation_ended=(line.attempt_id, line.spool_id, line.channel) in rows.ended_before,
            spool=spool,
        )
    )

    return PrintOnSpool(
        print_id=attempt.attempt_id,
        label=attempt.label,
        merged_ids=merged_records(attempt),
        later_part_ids=later_parts(attempt),
        began_at=earliest(
            start_of_line(line, spool) for line, spool in zip(lines, starts, strict=True)
        ),
        seen_running_until=attempt.ended_after,
        ended_by=attempt.effective_at,
        is_estimated=bool(estimates or reserved),
        estimates=estimates,
        used=used,
    )


def spool_for_line(
    line: SettlementLine, filaments: Sequence[Filament], settlements: Sequence[SettlementRow] = ()
) -> SpoolInPrint | None:
    """The slot evidence for a booked line, if the owner named a spool of that slot."""
    matching = [
        spool
        for use, found in filaments
        if line.channel is None or line.channel == use.channel
        for spool in found.spools
        if spool.spool_id == line.spool_id
    ]

    if not matching:
        return None

    # A provisional start can be settled by the actual time. Keep every definite
    # booking, including older ones, fixed unless its time is withdrawn.
    if any({PROVISIONAL_START_FACT: str(line.id)} in row.opened_lines for row in settlements):
        return replace(matching[0], began_at=earliest(spool.began_at for spool in matching))

    # An uncertain departure can open a question about the next spool. It says nothing
    # about when this one arrived relative to the weighing that its booking used.
    starts = [line.began_at, *(spool.began_at for spool in matching if spool.provisional_start)]
    return replace(matching[0], began_at=earliest(starts))


def _eligible_estimates(
    rows: PrintRows,
    attempt: AttemptUsage,
    line: SettlementLine,
    spool: SpoolInPrint | None,
    filaments: Sequence[Filament],
) -> Iterable[PrintUse]:
    if spool is not None:
        if spool.estimate_g is not None and spool.use.channel == line.channel:
            yield replace(spool.use, estimate_g=spool.estimate_g)

        return

    # The owner can replace the suggested spool. The estimate still has to fit the spool they
    # chose, and a swap still leaves the estimate undivided.
    for use, found in filaments:
        if (
            use.channel != line.channel
            or found.uncertain_swaps
            or found.has_gap_since
            or len(found.spools) > 1
            or any(one.joined_during for one in found.spools)
        ):
            continue

        named = replace(use, chosen_spool_id=line.spool_id)
        chosen = certain_spools(named, stretch_of(attempt), (), rows.stock_for(attempt)).spools

        if chosen and chosen[0].estimate_g is not None:
            yield replace(use, estimate_g=chosen[0].estimate_g)


def used_stretches(
    line: SettlementLine,
    entries: Sequence[LedgerEntry],
    ended_at: datetime | None,
    *,
    reservation_ended: bool = False,
    spool: SpoolInPrint | None = None,
) -> list[UsedStretch]:
    """What came off, and the part that nobody knows."""
    began_at = start_of_line(line, spool)
    stretches = [entry_stretch(entry, line, spool) for entry in entries]

    if line.grams is None:
        # With a known part after the weighing, only the part before it is unknown.
        unknown_until = line.split_at or ended_at
        stretches.append(
            UsedStretch(
                None,
                began_at,
                unknown_until,
                channel=line.channel,
                reservation_ended=reservation_ended,
            )
        )

    # 0 g is an answer too.
    return stretches or [
        UsedStretch(line.grams, began_at, ended_at, channel=line.channel),
    ]


def start_of_line(line: SettlementLine, spool: SpoolInPrint | None) -> datetime | None:
    """An owner-given split fixes the time of its parts."""
    return line.began_at if spool is None or line.split_at is not None else spool.began_at


def entry_stretch(
    entry: LedgerEntry, line: SettlementLine, spool: SpoolInPrint | None
) -> UsedStretch:
    """One ledger entry, where the slot facts and any owner-given split place it."""
    return UsedStretch(
        grams=abs(entry.grams),
        began_at=entry.began_at if line.split_at is not None else start_of_line(line, spool),
        ended_at=entry.occurred_at,
        is_estimate=Provenance(entry.provenance) not in CONFIRMED_AMOUNTS,
        waste_missing=line.waste_missing,
        channel=line.channel,
        follows_weighing=is_after_split(entry, line),
    )


def is_after_split(entry: LedgerEntry, line: SettlementLine) -> bool:
    """Whether these are the grams that came off after the weighing which divided the line."""
    return entry.began_at is not None and entry.began_at == line.split_at


def _estimates_for(
    uses: Iterable[PrintUse],
    channels: Collection[int | None],
    reserved: Sequence[ReservationRow],
    spare: SpareFilament,
) -> tuple[LinkedEstimate, ...]:
    """What the print's own estimate holds on its spool, unless its plate reserved there."""
    if reserved:
        return ()

    return tuple(
        LinkedEstimate(use.channel, spare.of(use.estimate_g), use.estimate_g, use.waste_missing)
        for use in uses
        if use.estimate_g is not None and use.channel in channels
    )


def _not_confirmed(
    attempt: AttemptUsage,
    found: Sequence[OpenUse],
    reserved: Sequence[ReservationRow],
    spare: SpareFilament,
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
        estimates=_estimates_for(estimated, {use.channel for use in estimated}, reserved, spare),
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

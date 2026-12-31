"""The prints that matter for what is on the spools, loaded together."""

from collections import defaultdict
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from uuid import UUID

from pydantic import TypeAdapter
from sqlalchemy import ColumnElement, and_, exists, func, or_, select
from sqlalchemy.orm import Session

from filamentry.spools.contracts import SlotKind, SlotStart, UsageLine
from filamentry.spools.forms_shown import (
    HOLDER_LINE_FACT,
    answered_beside_another,
    since_taken_back,
    slot_line_ids,
    uncertain_line_ids,
)
from filamentry.spools.logged_uses import Filament, Place, known_places, spools_of_logged
from filamentry.spools.models import (
    AttemptUsage,
    LedgerEntry,
    SettlementLine,
    SettlementRow,
    SlotInterval,
    Spool,
)
from filamentry.spools.print_contracts import PrintUse
from filamentry.spools.print_spools import (
    PrintStretch,
    certain_spools,
    overlaps,
)

_USES = TypeAdapter(tuple[PrintUse, ...])


def stored_uses(uses: tuple[PrintUse, ...]) -> list[dict[str, object]]:
    stored: list[dict[str, object]] = _USES.dump_python(uses, mode="json")

    # Keep ordinary reports byte-for-byte compatible with their earlier shape.
    for use in stored:
        if not use["unassigned_manual"]:
            del use["unassigned_manual"]
    return stored


def uses_of(attempt: AttemptUsage) -> tuple[PrintUse, ...]:
    """As it was told. Never empty: when nothing is known, one filament of any kind."""
    return _USES.validate_python(attempt.uses or ()) or (PrintUse(),)


def is_logged(attempt: AttemptUsage) -> bool:
    """By hand: the owner named the spools, and no printer said from which slots."""
    return any(use.known_when_named is not None for use in uses_of(attempt))


def places_when_named(attempt: AttemptUsage, spool_id: UUID) -> frozenset[Place]:
    """Of a print logged by hand: the slots that this spool was in during it, by what the slots said
    when the owner named the spools. A line without a slot belongs there (D4, criterion 64)."""
    [use, *_] = uses_of(attempt)

    return known_places(replace(use, chosen_spool_id=spool_id), stretch_of(attempt))


def merged_records(attempt: AttemptUsage) -> frozenset[UUID]:
    """The other records of this print, which were merged into it."""
    return frozenset(UUID(record_id) for record_id in attempt.merged_ids)


def later_parts(attempt: AttemptUsage) -> frozenset[UUID]:
    """Those of them that began when the print had been going on already."""
    return frozenset(UUID(record_id) for record_id in attempt.later_part_ids)


def stretch_of(attempt: AttemptUsage) -> PrintStretch:
    """When it ran: as confirmed with its usage, or else as it was last reported."""
    if attempt.is_settled:
        return PrintStretch(
            looked_from=attempt.started_at
            or _earliest(attempt.first_seen_at, attempt.ended_after, attempt.effective_at),
            began_at=attempt.started_at,
            ended_by=attempt.effective_at,
        )

    return PrintStretch(
        looked_from=attempt.reported_started_at
        or _earliest(
            attempt.first_seen_at, attempt.reported_ended_after, attempt.reported_ended_by
        ),
        began_at=attempt.reported_started_at,
        ended_by=attempt.reported_ended_by,
    )


def _earliest(*moments: datetime | None) -> datetime | None:
    """The first moment at which it was certainly there. None: nothing is known."""
    return min((moment for moment in moments if moment is not None), default=None)


def certainly_there_from() -> ColumnElement[datetime | None]:
    """``PrintStretch.looked_from`` of a confirmed print, for a query. LEAST skips nulls."""
    return func.coalesce(
        AttemptUsage.started_at,
        func.least(AttemptUsage.first_seen_at, AttemptUsage.ended_after, AttemptUsage.effective_at),
    )


@dataclass(frozen=True)
class PrintRows:
    """``lines`` are the current ones and ``entries`` what they took off, by the ID of the line.

    ``settlements`` are those since everything was last taken back, with the forms of the owner.
    ``ended_before`` has the spool and colour of every line whose grams were known before a
    correction made them unknown: the reservation that ended then doesn't come back.
    ``not_before`` is for prints with an unknown start (``PrintStretch``).
    """

    attempts: dict[UUID, AttemptUsage]
    lines: dict[UUID, list[SettlementLine]]
    entries: dict[UUID, list[LedgerEntry]]
    ended_before: set[tuple[UUID, UUID | None, int | None]]
    settlements: dict[UUID, list[SettlementRow]]
    not_before: dict[UUID, datetime]
    slots: dict[UUID, list[SlotInterval]]
    stock: Sequence[Spool]

    def line_places(
        self, attempt_id: UUID, spool_id: UUID, *, at_number: int | None = None
    ) -> frozenset[Place]:
        """A moved line keeps its source. Its new spool may have been in another slot."""
        unnumbered = {
            str(line.id)
            for line in self.lines.get(attempt_id, [])
            if line.spool_id == spool_id and line.channel is None
        }
        if any(
            fact.get(HOLDER_LINE_FACT) in unnumbered
            for row in self.settlements.get(attempt_id, [])
            if at_number is None or row.number <= at_number
            for fact in row.opened_lines or ()
        ):
            return frozenset({(SlotKind.EXTERNAL, None)})

        return places_when_named(self.attempts[attempt_id], spool_id)

    def before_quick(self, attempt: AttemptUsage) -> bool:
        rows = self.settlements.get(attempt.attempt_id, [])
        return bool(
            rows and {"before_quick": True} in max(rows, key=lambda row: row.number).opened_lines
        )

    def filaments_of(
        self,
        attempt: AttemptUsage,
        *,
        answers: Sequence[UsageLine] | None = None,
        for_unknown_spools: bool = False,
    ) -> list[Filament]:
        """The candidate spools and which still need an answer, by the given slot history."""
        uses = uses_of(attempt)
        stretch = replace(stretch_of(attempt), not_before=self.not_before.get(attempt.attempt_id))
        slots = self.slots_of(attempt)
        stock = self.stock_for(attempt)
        lines: Sequence[UsageLine | SettlementLine] = (
            self.lines.get(attempt.attempt_id, []) if answers is None else answers
        )
        settlements = self.settlements.get(attempt.attempt_id, [])
        with_grams = {line.spool_id for line in lines if line.grams is not None}
        open_spools = {line.spool_id for line in lines if line.grams is None}

        def answered(use: PrintUse) -> set[UUID]:
            earlier = answered_beside_another(settlements, (use.slot_kind, use.channel))

            # A correction can explicitly change known grams back to "Don't know yet".
            return {spool for spool in with_grams | (earlier - open_spools) if spool is not None}

        if any(use.known_when_named is not None for use in uses):
            # A generated line can be in the printer's saved uses of a hand-logged print.
            # Only the owner's own choices should provide independent evidence of a spool.
            tagged = uncertain_line_ids(settlements)
            suggested = {
                line.spool_id
                for line in self.lines.get(attempt.attempt_id, [])
                if line.id in tagged and line.spool_id is not None
            }
            named = tuple(use for use in uses if use.chosen_spool_id not in suggested) or uses

            if not any(use.chosen_spool_id is not None for use in named):
                # While a kept form is being booked again, the ledger can have its lines before
                # the printer reports their named spools. Keep their original slot facts.
                restored = dict.fromkeys(
                    line.spool_id for line in lines if line.spool_id is not None
                )

                if restored:
                    named = tuple(
                        replace(uses[0], chosen_spool_id=spool_id) for spool_id in restored
                    )

            return spools_of_logged(named, stretch, slots, stock, answered=answered)

        found = [
            (use, certain_spools(use, stretch, slots, stock, answered=answered(use)))
            for use in uses
        ]
        if (
            not lines
            or (answers is None and self.before_quick(attempt))
            or any(use.slot_kind not in (None, SlotKind.UNKNOWN) for use in uses)
        ):
            return found

        # A printer without a reported slot can still have an owner-confirmed spool.
        # A suggestion cannot supply its own evidence, or it would never be ruled out.
        provisional = (uncertain_line_ids(settlements) | slot_line_ids(settlements)).intersection(
            line.id for line in lines if isinstance(line, SettlementLine)
        )
        inferred = []
        for use in _slots_of_named_spools(lines, provisional, stretch, slots):
            of_slot = certain_spools(use, stretch, slots, stock, answered=answered(use))
            # Naming the only spool during a print doesn't establish a swap.
            # The printer never said it used this slot before that spool arrived.
            if (
                of_slot.uncertain_swaps
                or provisional
                or (len(of_slot.spools) > 1 and any(one.joined_during for one in of_slot.spools))
            ):
                inferred.append((use, replace(of_slot, has_gap=of_slot.has_gap_since)))

        # A hold can still belong to any of the original materials or colours.
        if for_unknown_spools:
            return [*inferred, *found]

        # The form matches a newly named mid-print spool to one colour itself. Reserve
        # that answer across ALL its slots, even one it occupied at the start. Only
        # independent answers can account for another original colour.
        joined = {
            spool.spool_id
            for _, group in inferred
            for spool in group.spools
            if answers is not None and spool.in_slot_from is not None
        }
        available = [
            line
            for line in lines
            if line.spool_id is not None
            and line.spool_id not in joined
            and not _suggested(line, provisional)
        ]
        remaining = list(found)
        for use, group in inferred:
            ids = {spool.spool_id for spool in group.spools}
            match = next(
                (
                    line
                    for line in available
                    if line.spool_id in ids and line.channel in (None, use.channel)
                ),
                None,
            )
            if match is not None and remaining:
                available.remove(match)
                remaining.pop(0)

        return [*inferred, *remaining]

    def uses_of(self, attempt: AttemptUsage) -> tuple[PrintUse, ...]:
        """Only the filaments themselves."""
        return tuple(use for use, _ in self.filaments_of(attempt))

    def slots_of(self, attempt: AttemptUsage) -> list[SlotInterval]:
        return [] if attempt.printer_id is None else self.slots.get(attempt.printer_id, [])

    def stock_for(self, attempt: AttemptUsage) -> list[Spool]:
        """A demo print uses sample spools only, and any other print the owner's own."""
        return [spool for spool in self.stock if spool.simulated == attempt.simulated]


def _suggested(line: UsageLine | SettlementLine, provisional: set[UUID]) -> bool:
    if isinstance(line, UsageLine):
        return line.from_slot_uncertainty or line.from_slot_history
    return line.id in provisional


def _slots_of_named_spools(
    lines: Sequence[UsageLine | SettlementLine],
    provisional: set[UUID],
    stretch: PrintStretch,
    slots: Sequence[SlotInterval],
) -> list[PrintUse]:
    start = stretch.began_at or stretch.not_before or stretch.looked_from
    if start is None:
        return []

    places: set[Place] = set()
    for line in lines:
        if line.spool_id is None or line.grams == 0:
            continue

        suggested = _suggested(line, provisional)
        for row in slots:
            if row.slot_kind == SlotKind.UNKNOWN or row.spool_id != line.spool_id:
                continue

            # A definite interval can still prove a suggested spool was there.
            if suggested and (row.since_unknown or row.channel != line.channel):
                continue

            if line.channel in (None, row.channel) and overlaps(row, start, stretch.ended_by):
                places.add((SlotKind(row.slot_kind), row.channel))

    return [PrintUse(slot_kind=kind, channel=channel) for kind, channel in sorted(places)]


def open_or_unclear() -> ColumnElement[bool]:
    """Prints that may hold a spool they have no line for."""
    line = SettlementLine
    has_open_line = exists().where(
        line.attempt_id == AttemptUsage.attempt_id,
        line.superseded_by_id.is_(None),
        or_(line.grams.is_(None), and_(line.spool_id.is_(None), line.grams > 0)),
    )
    # While it ran, or may have, a spool was put in a slot of its printer, or taken out of one.
    was_swapped = exists().where(
        SlotInterval.printer_id == AttemptUsage.printer_id,
        SlotInterval.voided_at.is_(None),
        SlotInterval.spool_id.is_not(None),
        or_(
            *(
                and_(
                    or_(AttemptUsage.started_at.is_(None), moment > certainly_there_from()),
                    moment < AttemptUsage.effective_at,
                )
                for moment in (SlotInterval.loaded_from, SlotInterval.loaded_until)
            )
        ),
    )
    # An undo gave a slot content back that lies over the whole print, or a part of it.
    came_back = exists().where(
        SlotInterval.printer_id == AttemptUsage.printer_id,
        SlotInterval.voided_at.is_(None),
        SlotInterval.came_back_from < AttemptUsage.effective_at,
        or_(
            SlotInterval.loaded_until.is_(None),
            SlotInterval.loaded_until > certainly_there_from(),
        ),
    )
    uncertain_swap = exists().where(
        SlotInterval.printer_id == AttemptUsage.printer_id,
        SlotInterval.voided_at.is_(None),
        SlotInterval.start_given == SlotStart.UNKNOWN,
        SlotInterval.spool_id.is_not(None),
        SlotInterval.loaded_from > certainly_there_from(),
    )
    is_settled = and_(AttemptUsage.settlement_number > 0, AttemptUsage.is_voided.is_(False))

    return and_(
        AttemptUsage.is_removed.is_(False),
        or_(
            and_(~is_settled, AttemptUsage.uses.is_not(None)),
            and_(is_settled, has_open_line),
            and_(
                is_settled,
                AttemptUsage.uses.is_not(None),
                or_(was_swapped, came_back, uncertain_swap),
            ),
        ),
    )


def load_prints(session: Session, conditions: Iterable[object]) -> PrintRows:
    """The prints for which one of these conditions holds, with all that belongs to them."""
    attempts = {
        attempt.attempt_id: attempt
        for attempt in session.scalars(
            select(AttemptUsage)
            .where(or_(*conditions))  # type: ignore[arg-type]
            .order_by(AttemptUsage.attempt_id)
            .execution_options(populate_existing=True)
        )
    }
    lines = _current_lines(session, attempts)
    found_lines = [line for of_attempt in lines.values() for line in of_attempt]
    slots = _slots(session, attempts.values())

    return PrintRows(
        attempts=attempts,
        lines=lines,
        entries=_entries(session, found_lines),
        ended_before=_ended_before(session, found_lines),
        settlements=_settlements(session, attempts),
        not_before=_not_before(session, attempts.values()),
        slots=slots,
        stock=session.scalars(select(Spool).order_by(Spool.code)).all() if attempts else [],
    )


def _not_before(session: Session, attempts: Iterable[AttemptUsage]) -> dict[UUID, datetime]:
    """A printer makes one print at a time, so a print whose start nobody knows began after the end
    of the one before it. Without such a print it can have begun at any time.

    Nobody saw the end of a print during which contact was lost: this one can have begun at any time
    since the other was last seen printing."""
    found: dict[UUID, datetime] = {}

    for attempt in attempts:
        stretch = stretch_of(attempt)
        looked_from = stretch.looked_from

        if stretch.began_at is not None or attempt.printer_id is None or looked_from is None:
            continue

        ended_by = func.coalesce(AttemptUsage.reported_ended_by, AttemptUsage.effective_at)
        ended_after = func.coalesce(
            AttemptUsage.reported_ended_after, AttemptUsage.ended_after, ended_by
        )
        last_end = session.scalar(
            select(func.max(ended_after)).where(
                AttemptUsage.printer_id == attempt.printer_id,
                AttemptUsage.attempt_id != attempt.attempt_id,
                AttemptUsage.is_removed.is_(False),
                ended_by <= looked_from,
            )
        )
        found[attempt.attempt_id] = last_end or datetime.min.replace(tzinfo=UTC)

    return found


def _current_lines(
    session: Session, attempt_ids: Collection[UUID]
) -> dict[UUID, list[SettlementLine]]:
    lines: dict[UUID, list[SettlementLine]] = defaultdict(list)

    for line in session.scalars(
        select(SettlementLine)
        .where(
            SettlementLine.attempt_id.in_(attempt_ids), SettlementLine.superseded_by_id.is_(None)
        )
        .order_by(SettlementLine.id)
        .execution_options(populate_existing=True)
    ):
        lines[line.attempt_id].append(line)

    return lines


def _entries(session: Session, lines: Sequence[SettlementLine]) -> dict[UUID, list[LedgerEntry]]:
    entries: dict[UUID, list[LedgerEntry]] = defaultdict(list)

    for entry in session.scalars(
        select(LedgerEntry)
        .where(LedgerEntry.settlement_line_id.in_([line.id for line in lines]))
        .order_by(LedgerEntry.occurred_at, LedgerEntry.id)
    ):
        assert entry.settlement_line_id is not None  # noqa: S101 - it was looked up by it
        entries[entry.settlement_line_id].append(entry)

    return entries


def _settlements(
    session: Session, attempt_ids: Collection[UUID]
) -> dict[UUID, list[SettlementRow]]:
    settlements: dict[UUID, list[SettlementRow]] = defaultdict(list)

    for row in session.scalars(
        select(SettlementRow)
        .where(SettlementRow.attempt_id.in_(attempt_ids))
        .order_by(SettlementRow.number)
        .execution_options(populate_existing=True)
    ):
        settlements[row.attempt_id].append(row)

    return {attempt_id: since_taken_back(of_print) for attempt_id, of_print in settlements.items()}


def _ended_before(
    session: Session, lines: Sequence[SettlementLine]
) -> set[tuple[UUID, UUID | None, int | None]]:
    """Only counts what was confirmed since everything was last taken back."""
    unknown = {line.attempt_id for line in lines if line.grams is None}

    if not unknown:
        return set()

    earlier = session.execute(
        select(SettlementLine, SettlementRow.number)
        .join(SettlementRow, SettlementRow.id == SettlementLine.settlement_id)
        .where(SettlementLine.attempt_id.in_(unknown), SettlementLine.grams.is_not(None))
    ).all()
    voided_at: dict[UUID, int] = {}

    for row in session.scalars(
        select(SettlementRow)
        .where(SettlementRow.attempt_id.in_(unknown), SettlementRow.void_reason.is_not(None))
        .order_by(SettlementRow.number)
    ):
        voided_at[row.attempt_id] = row.number

    return {
        (line.attempt_id, line.spool_id, line.channel)
        for line, number in earlier
        if number > voided_at.get(line.attempt_id, 0)
    }


def _slots(session: Session, attempts: Iterable[AttemptUsage]) -> dict[UUID, list[SlotInterval]]:
    slots: dict[UUID, list[SlotInterval]] = defaultdict(list)
    printers = {attempt.printer_id for attempt in attempts if attempt.printer_id is not None}

    for row in session.scalars(
        select(SlotInterval)
        .where(SlotInterval.printer_id.in_(printers), SlotInterval.voided_at.is_(None))
        .order_by(SlotInterval.loaded_from, SlotInterval.id)
        .execution_options(populate_existing=True)
    ):
        slots[row.printer_id].append(row)

    return slots

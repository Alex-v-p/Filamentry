"""Where confirmed usage stands in the history of its spool, compared with the weigh-ins."""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.core.errors import ConflictError
from filamentry.spools.administration import WeighedWhen
from filamentry.spools.contracts import UsageLine
from filamentry.spools.free_filament_order import Order
from filamentry.spools.free_filament_types import PrintOnSpool
from filamentry.spools.measuring import counted_readings, order_against
from filamentry.spools.models import (
    AttemptUsage,
    SettlementLine,
    SettlementRow,
    Spool,
    WeighIn,
)
from filamentry.spools.print_facts import began_by, earliest
from filamentry.spools.print_rows import (
    later_parts,
    load_prints,
    merged_records,
)
from filamentry.spools.print_spools import UseOfSpools

type _Confirmed = tuple[UUID | None, int | None, Decimal | None, Decimal | None, bool]


@dataclass(frozen=True)
class PlacedUsage:
    """Grams that came off between two moments."""

    grams: Decimal
    began_at: datetime | None
    occurred_at: datetime


@dataclass(frozen=True)
class PlacedLine:
    """``split_at``: the weigh-in that the part after it is about. Without grams: no entries."""

    began_at: datetime | None
    split_at: datetime | None
    entries: tuple[PlacedUsage, ...]


@dataclass(frozen=True)
class _Split:
    """A weigh-in at ``at`` divides the use of a spool that began at ``began_at``."""

    began_at: datetime | None
    at: datetime


@dataclass(frozen=True)
class _BookedBefore:
    """How a line stood in the history when it was booked. ``split_at`` None: undivided.

    ``joined_at`` is when its spool joined, as far as was known then. The other times are those of
    the print.
    """

    weigh_in_id: UUID | None
    split_at: datetime | None
    booked_at: datetime
    joined_at: datetime | None
    started_at: datetime | None
    ended_at: datetime | None


@dataclass(frozen=True)
class Placement:
    """One confirmed print, with its spools and what is known about each.

    ``readings`` are the weigh-ins that count, in order. ``before`` has the lines that this print
    had before; of the same line twice, the last one. ``books_again``: see ``Settlement``.
    """

    attempt: AttemptUsage
    joined_at: Mapping[UUID, datetime | None]
    readings: Mapping[UUID, Sequence[WeighIn]]
    before: Mapping[_Confirmed, _BookedBefore]
    books_again: bool = False
    provisional_starts: frozenset[UUID] = frozenset()

    def previously_logged(self, usage: UsageLine) -> bool:
        """Restore the actual debit on Undo, including snapshots predating line facts."""
        if not self.books_again:
            return False
        previous = self.before.get(_confirmed(usage))
        return bool(
            previous
            and previous.started_at is None
            and previous.joined_at is not None
            and previous.joined_at == previous.ended_at
        )

    def began_at(self, spool_id: UUID) -> datetime | None:
        """When this spool joined: the start of the print, or the swap."""
        return self.joined_at.get(spool_id, self.attempt.started_at)

    def order_of(self, spool_id: UUID) -> Order:
        """The print compared with the last amount of this spool."""
        readings = self.readings[spool_id]

        return self._order_against(spool_id, readings[-1]) if readings else Order.AFTER_ANCHOR

    def place(self, usage: UsageLine, spool: Spool) -> PlacedLine:
        """The entries for one line. A weigh-in during the print splits them where that is known.

        What the weigh-ins already contain is not decided here but at every read, so undoing one
        later gives the right amount by itself.

        Raises ConflictError: ``weigh_in_during_print`` when a weigh-in fell during the print, or
        may have, and the line doesn't say what came off after it; ``weigh_in_not_during_print``
        when it says so while there was no such weigh-in.
        """
        ended_at = self.attempt.effective_at
        assert ended_at is not None  # noqa: S101 - set at the first settlement
        began_at = self.began_at(spool.id)
        after_g = usage.after_weigh_in_g

        if after_g is not None and usage.is_at_least:
            # Known to have come off, but not on which side of any weighing.
            return PlacedLine(began_at, None, (PlacedUsage(after_g, began_at, ended_at),))

        if after_g is not None:
            split = self._split(usage, spool)

            if split is not None:
                return _divided(usage, after_g, split, ended_at)

        if not usage.grams:
            return PlacedLine(began_at, None, ())

        is_during = self.order_of(spool.id) is Order.AROUND_ANCHOR

        if is_during and not (usage.part_after_unknown or self._was_accepted(usage, spool)):
            reading = self.readings[spool.id][-1]
            raise ConflictError(
                f"{spool.label} was weighed while this print may have been running. How much of the"
                " filament was used after that weighing?",
                code="weigh_in_during_print",
                context={
                    "spool_id": str(spool.id),
                    "weigh_in_id": str(reading.id),
                    "weighed_at": reading.measured_at.isoformat(),
                    "effective_weighed_at": reading.place_at.isoformat(),
                },
            )

        return PlacedLine(began_at, None, (PlacedUsage(usage.grams, began_at, ended_at),))

    def _was_accepted(self, usage: UsageLine, spool: Spool) -> bool:
        """Whether this line was booked before while the last weighing lay during the print already.
        Then the owner isn't asked again, and nobody knows what came off after it.

        Other times that put the weighing in the print are a new question. With the same times only
        a slot can have moved it there, which is asked about in the form of the print.
        """
        before = self.before.get(_confirmed(usage))
        reading = self.readings[spool.id][-1]

        if not self.books_again or before is None or reading.created_at > before.booked_at:
            return False

        has_same_times = (before.started_at, before.ended_at) == (
            self.attempt.started_at,
            self.attempt.effective_at,
        )
        order_then = order_against(
            PrintOnSpool(
                print_id=self.attempt.attempt_id,
                label=None,
                merged_ids=merged_records(self.attempt),
                later_part_ids=later_parts(self.attempt),
                began_at=before.joined_at,
                seen_running_until=None,
                ended_by=before.ended_at,
            ),
            reading,
        )

        return has_same_times or order_then is Order.AROUND_ANCHOR

    def _split(self, usage: UsageLine, spool: Spool) -> _Split | None:
        """Where the part after the weighing begins. None: there is nothing to divide.

        The part after is about one weighing: the last one that the owner's form had. So a line
        that is booked again is divided where it was before, also when another weighing during the
        print counts now, and never at that one.
        """
        before = self.before.get(_confirmed(usage))

        if usage.weigh_in_id is not None:
            # The total can be edited independently of the saved portion.
            # Look up that boundary by ID even if the total no longer matches.
            before = next(
                (
                    record
                    for key, record in self.before.items()
                    if key[0] == spool.id
                    and record.weigh_in_id == usage.weigh_in_id
                    and record.split_at is not None
                ),
                None,
            )

        if self.books_again and before is not None:
            return self._as_before(before, spool)

        began_at = self.began_at(spool.id)
        during = self._last_during(spool.id)

        if usage.weigh_in_id and (not during or during.id != usage.weigh_in_id):
            # An inherited split stays at the original boundary even if Undo has
            # since exposed an earlier weighing. Never move it to that weighing.
            return self._as_before(before, spool) if before else None
        if during is not None:
            if during.relation in (WeighedWhen.AFTER_START, WeighedWhen.AFTER_END):
                # The part before the weighing has to begin before it.
                began_at = began_by(began_at, during.place_at)

            return _Split(began_at, during.place_at)

        # That weighing was undone since, and the owner repeats the answer about it.
        as_before = None if before is None else self._as_before(before, spool)

        if as_before is not None:
            return as_before

        was_over = self.order_of(spool.id) is Order.BEFORE_ANCHOR
        came_after_g = Decimal(0) if was_over else usage.grams

        # A weighing that was added or undone since makes the owner's words no less true.
        was_whole = before is not None and before.split_at is None

        if usage.after_weigh_in_g == came_after_g or was_whole:
            return None

        raise ConflictError(
            f"{spool.label} wasn't weighed during this print. Check the print again.",
            code="weigh_in_not_during_print",
            context={"spool_id": str(spool.id)},
        )

    def _as_before(self, before: _BookedBefore, spool: Spool) -> _Split | None:
        split_at = before.split_at

        if split_at is None:
            return None

        # "After it started" counts for a weighing from before the time that the owner gives as the
        # start too, as it did when the line was booked first.
        was_said_during = any(
            reading.place_at == split_at
            and self._order_against(spool.id, reading) is Order.AROUND_ANCHOR
            for reading in self.readings[spool.id]
        )

        if not was_said_during and not self._was_running_at(split_at):
            return None

        return _Split(began_by(self.began_at(spool.id), split_at), split_at)

    def answer_for(self, usage: UsageLine, previous: SettlementLine | None) -> UUID | None:
        """Bind an answer once. Rebooking or editing the total keeps its original boundary."""
        if (
            usage.spool_id is None
            or usage.is_at_least
            or (usage.after_weigh_in_g is None and not usage.part_after_unknown)
        ):
            return None

        if self.books_again:
            return usage.weigh_in_id

        reading = self._last_during(usage.spool_id)
        if usage.weigh_in_id is None:
            # Older clients sent an answer without the ID. A move or an existing
            # uncertain allocation is not a new answer about the current reading.
            if previous and (previous.spool_id != usage.spool_id or previous.part_after_unknown):
                return None
            return reading.id if reading else None

        if reading and usage.weigh_in_id == reading.id:
            return reading.id
        if (
            previous
            and previous.spool_id == usage.spool_id
            and previous.weigh_in_id == usage.weigh_in_id
            and previous.after_weigh_in_g == usage.after_weigh_in_g
            and previous.part_after_unknown == usage.part_after_unknown
        ):
            return usage.weigh_in_id
        raise ConflictError(
            "The weighing changed. Check the print again.", code="weigh_in_not_during_print"
        )

    def _last_during(self, spool_id: UUID) -> WeighIn | None:
        """The last weigh-in during the print, also when a later one was after its end."""
        return next(
            (
                reading
                for reading in reversed(self.readings[spool_id])
                if self._order_against(spool_id, reading) is Order.AROUND_ANCHOR
            ),
            None,
        )

    def _order_against(self, spool_id: UUID, reading: WeighIn) -> Order:
        on_spool = PrintOnSpool(
            print_id=self.attempt.attempt_id,
            label=None,
            merged_ids=merged_records(self.attempt),
            later_part_ids=later_parts(self.attempt),
            began_at=self.began_at(spool_id),
            seen_running_until=self.attempt.ended_after,
            ended_by=self.attempt.effective_at,
        )

        return order_against(on_spool, reading)

    def _was_running_at(self, moment: datetime) -> bool:
        started_at, ended_at = self.attempt.started_at, self.attempt.effective_at
        has_begun = started_at is None or started_at < moment

        return has_begun and ended_at is not None and moment < ended_at


def _divided(usage: UsageLine, after_g: Decimal, split: _Split, ended_at: datetime) -> PlacedLine:
    # Without a total nobody knows the part before the weighing.
    before_g = Decimal(0) if usage.grams is None else usage.grams - after_g
    parts = (
        PlacedUsage(before_g, split.began_at, split.at),
        PlacedUsage(after_g, split.at, ended_at),
    )

    return PlacedLine(split.began_at, split.at, tuple(part for part in parts if part.grams > 0))


def _confirmed(line: UsageLine | SettlementLine) -> _Confirmed:
    """What the owner said about one spool and colour, to find the same line again."""
    is_at_least = line.grams is None and line.part_after_unknown

    return line.spool_id, line.channel, line.grams, line.after_weigh_in_g, is_at_least


def load_placement(
    session: Session,
    attempt: AttemptUsage,
    spool_ids: Collection[UUID],
    *,
    books_again: bool = False,
) -> Placement:
    """Requires the times of the attempt as they are confirmed, and the locks on the spools."""
    rows = load_prints(session, [AttemptUsage.attempt_id == attempt.attempt_id])
    of_uses: list[UseOfSpools] = []

    if attempt.uses is not None:
        of_uses = [of_use for _, of_use in rows.filaments_of(attempt)]

    earlier = session.execute(
        select(SettlementLine, SettlementRow)
        .join(SettlementRow, SettlementRow.id == SettlementLine.settlement_id)
        .where(SettlementLine.attempt_id == attempt.attempt_id)
        .order_by(SettlementLine.id)
    ).all()

    return Placement(
        attempt=attempt,
        joined_at={spool_id: _joined_at(attempt, of_uses, spool_id) for spool_id in spool_ids},
        readings={spool_id: counted_readings(session, spool_id) for spool_id in spool_ids},
        before={
            _confirmed(line): _BookedBefore(
                weigh_in_id=line.weigh_in_id,
                split_at=line.split_at,
                booked_at=line.created_at,
                joined_at=line.began_at,
                started_at=settlement.started_at,
                ended_at=settlement.effective_at,
            )
            for line, settlement in earlier
        },
        books_again=books_again,
        provisional_starts=frozenset(
            spool.spool_id
            for of_use in of_uses
            for spool in of_use.spools
            if spool.provisional_start
        ),
    )


def _joined_at(
    attempt: AttemptUsage, of_uses: Sequence[UseOfSpools], spool_id: UUID
) -> datetime | None:
    """The earliest moment at which the print can have begun to use this spool."""
    as_known = [
        spool.began_at
        for of_use in of_uses
        for spool in of_use.spools
        if spool.spool_id == spool_id
    ]

    if as_known:
        return earliest(as_known)

    # Not known to have been in a slot of the print, so it came in where nobody knows the spool.
    in_gaps = [of_use.gap_began_at for of_use in of_uses if of_use.has_gap]

    return earliest(in_gaps) if in_gaps else attempt.started_at

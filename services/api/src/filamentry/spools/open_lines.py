"""Open lines in confirmed prints, "Don't know yet", that a change of a slot books or takes away."""

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.signals import Provenance
from filamentry.spools.attempts import active_lines, lock_attempt
from filamentry.spools.contracts import (
    PRINTS_WITH_OTHER_LINES_FACT,
    AttemptTimes,
    Settlement,
    UsageLine,
)
from filamentry.spools.forms_shown import spools_named_first, uncertain_line_ids
from filamentry.spools.logged_uses import Filament, spools_of_logged
from filamentry.spools.models import AttemptUsage, SettlementRow
from filamentry.spools.partial_usage import as_usage
from filamentry.spools.print_contracts import PrintUse
from filamentry.spools.print_rows import (
    PrintRows,
    load_prints,
    stored_uses,
    stretch_of,
    uses_of,
)
from filamentry.spools.settlements import settle_now

OPENED_FACT = "opened_lines"
CLOSED_FACT = "closed_lines"
KEPT_OPEN_FACT = "kept_open_lines"


@dataclass(frozen=True)
class OpenLine:
    """A line without grams. ``spool_id`` None: "Unknown spool"."""

    attempt_id: UUID
    spool_id: UUID | None
    channel: int | None
    from_uncertainty: bool = field(default=False, compare=False)

    def is_said_in(self, lines: Iterable[UsageLine]) -> bool:
        """Whether one of these lines is about this spool already."""
        if self.spool_id is not None:
            return any(line.spool_id == self.spool_id for line in lines)

        return any(line.spool_id is None and line.channel in (None, self.channel) for line in lines)

    def as_fact(self) -> dict[str, Any]:
        return {
            "attempt_id": str(self.attempt_id),
            "spool_id": None if self.spool_id is None else str(self.spool_id),
            "channel": self.channel,
            **({"from_uncertainty": True} if self.from_uncertainty else {}),
        }

    @classmethod
    def from_fact(cls, stored: Mapping[str, Any]) -> OpenLine:
        spool_id = stored["spool_id"]

        return cls(
            UUID(stored["attempt_id"]),
            None if spool_id is None else UUID(spool_id),
            stored["channel"],
            from_uncertainty=stored.get("from_uncertainty", False),
        )


@dataclass(frozen=True)
class ReopenedPrints:
    """What one change did. ``kept``: lines of an earlier change that are still open for the same
    reason.

    ``opened`` and ``closed`` also have the lines of prints that aren't charged to the spool of the
    slot now. ``booked_in`` are the prints of which the lines really changed.
    """

    opened: tuple[OpenLine, ...] = ()
    closed: tuple[OpenLine, ...] = ()
    kept: tuple[OpenLine, ...] = ()
    booked_in: frozenset[UUID] = frozenset()

    @property
    def opened_in(self) -> set[UUID]:
        return {line.attempt_id for line in self.opened if line.attempt_id in self.booked_in}

    @property
    def attempt_ids(self) -> list[UUID]:
        """The prints of which an undo of this can change the lines."""
        return sorted({line.attempt_id for line in (*self.opened, *self.closed)})

    def as_facts(self) -> dict[str, Any]:
        return {
            OPENED_FACT: [line.as_fact() for line in self.opened],
            CLOSED_FACT: [line.as_fact() for line in self.closed],
            KEPT_OPEN_FACT: [line.as_fact() for line in self.kept],
            PRINTS_WITH_OTHER_LINES_FACT: [str(one) for one in self.attempt_ids],
        }


NOTHING_REOPENED = ReopenedPrints()


# --- Booking --------------------------------------------------------------------------------------


def joined_prints(lines: Iterable[OpenLine], spool_id: UUID) -> frozenset[UUID]:
    """The prints in which this spool has an open line because it joined by an undo."""
    return frozenset(line.attempt_id for line in lines if line.spool_id == spool_id)


def book_lines(
    session: Session,
    beside: UUID | None,
    *,
    close: Sequence[OpenLine],
    open_: Sequence[OpenLine],
    joined_in: Collection[UUID] = (),
) -> ReopenedPrints:
    """Of prints that are charged to ``beside``; returns what was really opened and closed there.
    None: whatever they are charged to. An open line of ``beside`` itself in the prints of
    ``joined_in`` charges nothing to it, and is opened and closed whatever else they have.

    A print that isn't charged to it, because its grams moved to another spool, stays as it is. Its
    lines are returned as they were given, for when that move is undone.
    """
    opened: list[OpenLine] = []
    closed: list[OpenLine] = []
    booked_in: set[UUID] = set()

    for attempt_id in sorted({line.attempt_id for line in (*close, *open_)}):
        attempt = lock_attempt(session, attempt_id)

        if not attempt.is_settled:
            continue

        active = active_lines(session, attempt_id)
        lines = [as_usage(line) for line in active]
        wanted_open = [line for line in open_ if line.attempt_id == attempt_id]
        wanted_close = [line for line in close if line.attempt_id == attempt_id]
        is_charged = beside is None or any(
            line.spool_id == beside and (line.grams is not None or attempt_id not in joined_in)
            for line in lines
        )

        if not is_charged:
            opened += [line for line in wanted_open if line.spool_id != beside]
            closed += [line for line in wanted_close if line.spool_id != beside]
            wanted_open = [line for line in wanted_open if line.spool_id == beside]
            wanted_close = [line for line in wanted_close if line.spool_id == beside]

        to_close = {(line.spool_id, line.channel): line for line in wanted_close}
        for line in active:
            key = (line.spool_id, line.channel)
            closing = to_close.get(key)

            if closing is not None and closing.from_uncertainty:
                origin = session.get_one(SettlementRow, line.settlement_id)

                if line.id not in uncertain_line_ids((origin,)):
                    # Undo can replay a provisional opening after the owner has named the spool.
                    del to_close[key]

        kept = [
            line
            for line in lines
            if line.grams is not None
            or line.after_weigh_in_g is not None
            or (line.spool_id, line.channel) not in to_close
        ]
        to_open = [line for line in wanted_open if not line.is_said_in(kept)]
        booked = [*kept, *(as_open_usage(line) for line in to_open)]

        if not booked or set(booked) == set(lines):
            continue

        opened += to_open
        closed += [to_close[line.spool_id, line.channel] for line in lines if line not in kept]
        booked_in.add(attempt_id)
        settle_now(
            session,
            # Not recorded: the entry of the slot change says who.
            OWNER,
            Settlement(
                attempt_id=attempt_id,
                planned_run_id=None,
                times=AttemptTimes(attempt.started_at, attempt.ended_after, attempt.effective_at),
                lines=tuple(booked),
                request_key="",
                corrects=attempt.settlement_number,
                simulated=attempt.simulated,
                record_event=False,
            ),
        )

    return ReopenedPrints(
        opened=tuple(opened), closed=tuple(closed), booked_in=frozenset(booked_in)
    )


def as_open_usage(line: OpenLine) -> UsageLine:
    return UsageLine(
        line.spool_id,
        line.channel,
        None,
        Provenance.MANUAL,
        from_slot_history=True,
        from_slot_uncertainty=line.from_uncertainty,
    )


# --- Spools that left the print -------------------------------------------------------------------


class SpoolsThatLeft:
    """The open lines that go when a change takes a spool, or an unknown one, out of a slot again.

    The owner can have saved the form with "Don't know yet" while the spool was in the print, so the
    line isn't only there because of the slots (D4, "goes again ... unless its grams were
    confirmed"). Only for what joined during the print: when the change is taken back, that joins
    again by itself. Make it before the slots change; requires the locks on these prints.
    """

    def __init__(
        self, session: Session, attempt_ids: Collection[UUID], *, only_by_hand: bool = False
    ) -> None:
        self._session = session
        self._attempt_ids = attempt_ids
        self._only_by_hand = only_by_hand
        self._joined_before, _ = self._in_prints()

    def close_lines(self, *, besides: Collection[UUID] = ()) -> frozenset[UUID]:
        """Returns the prints that lost a line, excluding ``besides``."""
        self._session.flush()
        _, there_now = self._in_prints()
        gone = [line for line in self._joined_before - there_now if line.attempt_id not in besides]
        booked = book_lines(self._session, None, close=gone, open_=())

        for line in booked.closed:
            forget_open_spool(self._session, line)

        return booked.booked_in

    def _in_prints(self) -> tuple[set[OpenLine], set[OpenLine]]:
        """What joined these prints, and everything that is in them."""
        rows = load_prints(self._session, [AttemptUsage.attempt_id.in_(self._attempt_ids)])
        joined: set[OpenLine] = set()
        there: set[OpenLine] = set()

        for attempt_id, attempt in rows.attempts.items():
            is_by_hand = _is_by_hand(uses_of(attempt))

            if not attempt.is_settled or (self._only_by_hand and not is_by_hand):
                continue

            filaments = (
                _filaments_by_slots(rows, attempt) if is_by_hand else rows.filaments_of(attempt)
            )
            # A line can have another slot, or none, and is about the same spool.
            channels = {line.channel for line in rows.lines.get(attempt_id, [])}

            for use, of_use in filaments:
                for spool in of_use.spools:
                    lines = {OpenLine(attempt_id, spool.spool_id, one) for one in channels}
                    there |= lines

                    if spool.joined_during:
                        joined |= lines

                # In a print logged by hand an unknown spool would not join again.
                if of_use.has_gap:
                    unknown = OpenLine(attempt_id, None, use.channel)
                    there.add(unknown)

                    if of_use.has_gap_since and not is_by_hand:
                        joined.add(unknown)

        return joined, there


def forget_open_spool(session: Session, line: OpenLine) -> None:
    """Stop reporting a spool that a hand-logged print only named on a provisional line."""
    if line.spool_id is None:
        return

    attempt = session.get_one(AttemptUsage, line.attempt_id)
    uses = uses_of(attempt)
    kept = tuple(use for use in uses if use.chosen_spool_id != line.spool_id)

    if _is_by_hand(uses) and kept:
        attempt.uses = stored_uses(kept)


def _is_by_hand(uses: Collection[PrintUse]) -> bool:
    return any(use.known_when_named is not None for use in uses)


def _filaments_by_slots(rows: PrintRows, attempt: AttemptUsage) -> list[Filament]:
    """Of a print logged by hand, as if the owner had only named the spools with grams and those of
    the first form. A later form lists a spool that joined by itself too."""
    uses = uses_of(attempt)
    first = spools_named_first(rows.settlements.get(attempt.attempt_id, []))

    if first is None:
        return rows.filaments_of(attempt)

    joined = {
        line.spool_id
        for line in rows.lines.get(attempt.attempt_id, [])
        if line.grams is None and line.after_weigh_in_g is None and line.spool_id not in first
    }
    named = [use for use in uses if use.chosen_spool_id not in joined - {None}]

    if not named:
        return rows.filaments_of(attempt)

    return spools_of_logged(
        named, stretch_of(attempt), rows.slots_of(attempt), rows.stock_for(attempt)
    )

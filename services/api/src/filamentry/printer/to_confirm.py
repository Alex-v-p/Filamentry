"""The prints that wait for the owner, in two groups (D6, "Prints to confirm").

One function decides about a print, for the list and for accepting. Accepting asks it again under
the locks, so an old list on another device decides nothing.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.printer import same_print, views
from filamentry.printer.completion import to_confirm
from filamentry.printer.contents import contents_of, known_plate
from filamentry.printer.contracts import AttemptState, OwnerResult, WaitingBecause
from filamentry.printer.form_facts import basis_of
from filamentry.printer.form_lines import (
    DraftLine,
    as_form_lines,
    draft_lines,
    questions_about,
    spool_ref,
)
from filamentry.printer.models import Attempt
from filamentry.printer.pieces import proposed_copies
from filamentry.printer.result_contracts import (
    EmptyBecause,
    NeedsNumber,
    PrintsToConfirm,
    SpoolGrams,
    WaitingPrint,
)
from filamentry.printer.results import is_by_hand, is_counted, outcome_of
from filamentry.printer.saved_form import Confirmation, ContentResult
from filamentry.spools import service as spools
from filamentry.spools.contracts import SpoolStock
from filamentry.spools.free_filament_types import HeldAs

_ZERO = Decimal(0)

_WITHOUT_GRAMS = {
    EmptyBecause.ESTIMATE_OLD: NeedsNumber.ESTIMATE_OLD,
    EmptyBecause.NOT_CONFIRMED: NeedsNumber.ESTIMATE_NOT_CONFIRMED,
    EmptyBecause.CHANGED_DURING_PRINT: NeedsNumber.SPOOL_CHANGED,
}


@dataclass
class StillThere:
    """What is left on each spool while the estimates of one group are counted together."""

    session: Session
    _left: dict[UUID, Decimal | None] = field(default_factory=dict)

    def takes(self, lines: Iterable[DraftLine]) -> bool:
        """False, and nothing is counted, when one of the spools hasn't enough left. A spool that
        was never weighed is allowed."""
        needed: dict[UUID, Decimal] = {}

        for line in lines:
            # What was measured is off the spool already.
            if line.stock is not None and line.grams is not None and not line.is_measured:
                spool_id = line.stock.spool_id
                needed[spool_id] = needed.get(spool_id, _ZERO) + line.grams

        for spool_id in needed.keys() - self._left.keys():
            self._left[spool_id] = spools.free_filament(self.session, [spool_id])[spool_id].net_g

        if any(
            (left := self._left[spool_id]) is not None and grams > left
            for spool_id, grams in needed.items()
        ):
            return False

        for spool_id, grams in needed.items():
            left = self._left[spool_id]
            self._left[spool_id] = None if left is None else left - grams

        return True


def why_it_needs_a_number(
    session: Session, attempt: Attempt, lines: Sequence[DraftLine], still_there: StillThere
) -> NeedsNumber | None:
    """The first reason that applies, in the order of J15.18. None: its estimate can be accepted,
    and is counted in ``still_there``."""
    if attempt.state == AttemptState.RUNNING:
        return NeedsNumber.STILL_PRINTING

    # A weighing can settle the stock without saying anything about the result.
    if attempt.usage_confirmed and attempt.owner_result is None:
        return NeedsNumber.RESULT_NOT_KNOWN

    is_unknown = outcome_of(attempt) is AttemptState.ENDED_UNKNOWN

    if attempt.owner_result == OwnerResult.UNKNOWN or (is_unknown and not attempt.waiting_because):
        return NeedsNumber.RESULT_NOT_KNOWN

    if is_counted(attempt):
        return _why_it_is_open(lines)

    if _asks_whether_it_is_the_same(session, attempt):
        return NeedsNumber.SAME_PRINT

    if attempt.waiting_because == WaitingBecause.MERGED:
        return NeedsNumber.MERGED

    plate = known_plate(session, attempt.plate_id)

    if plate is not None and plate.unassigned_objects:
        return NeedsNumber.PART_NOT_RECOGNISED

    return _why_its_grams_are_asked(session, attempt, lines, still_there)


def _asks_whether_it_is_the_same(session: Session, attempt: Attempt) -> bool:
    if attempt.waiting_because == WaitingBecause.SAME_PRINT:
        return True

    others = same_print.open_questions(session, attempt)

    return bool(others) and (is_by_hand(attempt) or same_print.must_answer_first(attempt, others))


def _why_its_grams_are_asked(
    session: Session, attempt: Attempt, lines: Sequence[DraftLine], still_there: StillThere
) -> NeedsNumber | None:
    if any(line.was_changed for line in lines):
        return NeedsNumber.SPOOL_CHANGED

    if any(line.stock is None for line in lines):
        return NeedsNumber.SPOOL_UNKNOWN

    if questions_about(session, attempt, lines):
        return NeedsNumber.WEIGHED_IN_BETWEEN

    if attempt.waiting_because is not None:
        return NeedsNumber.NOT_CONFIRMED

    without_grams = [line for line in lines if line.grams is None]

    if outcome_of(attempt) is not AttemptState.SUCCEEDED:
        return NeedsNumber.NO_ESTIMATE

    if without_grams:
        because = without_grams[0].empty_because or EmptyBecause.NONE

        return _WITHOUT_GRAMS.get(because, NeedsNumber.NO_ESTIMATE)

    # Only what the printer reported as finished is accepted without looking at it.
    if is_by_hand(attempt):
        return NeedsNumber.NOT_CONFIRMED

    return None if still_there.takes(lines) else NeedsNumber.MORE_THAN_LEFT


def _why_it_is_open(lines: Sequence[DraftLine]) -> NeedsNumber:
    if any(line.stock is None for line in lines):
        return NeedsNumber.SPOOL_UNKNOWN

    if any(line.saved is None for line in lines):
        return NeedsNumber.SPOOL_CHANGED

    return NeedsNumber.SPOOL_STILL_OPEN


def accepted_form(session: Session, attempt: Attempt, lines: Sequence[DraftLine]) -> Confirmation:
    """The estimate as the owner's answer: every piece is good, and whether it fits stays open."""
    return Confirmation(
        result=OwnerResult.GOOD,
        lines=tuple(usage for line in lines if (usage := line.as_usage()) is not None),
        contents=tuple(
            ContentResult(row.revision_id, *proposed_copies(AttemptState.SUCCEEDED, row.copies))
            for row in contents_of(session, attempt.id)
        ),
    )


def oldest_end_first(attempt: Attempt) -> tuple[bool, datetime, UUID]:
    """Those without a known end come last."""
    return attempt.ended_by is None, attempt.ended_by or attempt.created_at, attempt.id


# --- The list -------------------------------------------------------------------------------------


def prints_to_confirm(session: Session) -> PrintsToConfirm:
    attempts = sorted(
        session.scalars(to_confirm(include_missing_results=True)), key=oldest_end_first
    )
    still_there = StillThere(session)
    found: list[tuple[Attempt, list[DraftLine], NeedsNumber | None]] = []

    for attempt in attempts:
        lines = draft_lines(session, attempt)
        reason = why_it_needs_a_number(session, attempt, lines, still_there)
        found.append((attempt, lines, reason))

    shown = views.attempt_views(session, [attempt for attempt, _, _ in found])
    rows = [
        WaitingPrint(
            attempt=view,
            basis=basis_of(session, attempt),
            reason=reason,
            lines=as_form_lines(session, attempt, lines),
        )
        for view, (attempt, lines, reason) in zip(shown, found, strict=True)
    ]
    # Newest end first, and an unknown end last.
    known = [row for row in rows if row.attempt.ended_by is not None][::-1]
    ordered = [*known, *(row for row in rows if row.attempt.ended_by is None)]
    first_group = [(attempt, lines) for attempt, lines, reason in found if reason is None]

    return PrintsToConfirm(
        with_estimate=[row for row in ordered if row.reason is None],
        needs_number=[row for row in ordered if row.reason is not None],
        takes=_taken_off(first_group),
        already_weighed=[
            spool_ref(stock) for stock in _stock_of(first_group, is_measured=True).values()
        ],
        releases=_released(session, first_group),
    )


type _Group = Sequence[tuple[Attempt, Sequence[DraftLine]]]


def _stock_of(group: _Group, *, is_measured: bool | None = None) -> dict[UUID, SpoolStock]:
    return {
        line.stock.spool_id: line.stock
        for _, lines in group
        for line in lines
        if line.stock is not None and is_measured in (None, line.is_measured)
    }


def _taken_off(group: _Group) -> list[SpoolGrams]:
    """Only what really comes off: a spool that was weighed after the print stays as it is."""
    stock = _stock_of(group, is_measured=False)

    return [
        SpoolGrams(
            spool=spool_ref(one),
            grams=sum(
                (
                    line.grams or _ZERO
                    for _, lines in group
                    for line in lines
                    if line.stock is not None
                    and line.stock.spool_id == spool_id
                    and not line.is_measured
                ),
                _ZERO,
            ),
        )
        for spool_id, one in stock.items()
    ]


def _released(session: Session, group: _Group) -> list[SpoolGrams]:
    """What these prints hold now, on every spool: also what their plate reserved on another one."""
    print_ids = {attempt.id for attempt, _ in group}

    if not print_ids:
        return []

    stock = {one.spool_id: one for one in spools.list_stock(session)}
    released = []

    for spool_id, free in spools.free_filament(session).items():
        grams = sum(
            (
                hold.grams
                for hold in free.holds
                if hold.print_id in print_ids
                and hold.grams is not None
                and hold.held_as in (HeldAs.RESERVATION, HeldAs.LINKED_ESTIMATE)
            ),
            _ZERO,
        )

        if grams > 0:
            released.append(SpoolGrams(spool=spool_ref(stock[spool_id]), grams=grams))

    return released

"""What the form of a print showed when the owner confirmed it.

The slots can change afterwards, more than once and back again. A later change only asks for a
spool when no form that the owner saved had grams for it beside the other one (D4, '"Since when"
corrected to a later moment'). So the answer is stored with the confirmation, and never worked out
from the slots as they are now.
"""

from collections import Counter
from collections.abc import Collection, Iterable, Sequence
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.spools.contracts import ShownSpool, SlotKind, UsageLine
from filamentry.spools.models import SettlementLine, SettlementRow

# In a line that was opened because of a slot change, or its undo, while the print was taken back:
# the entry of that change.
CHANGE_FACT = "change_id"
SLOT_LINE_FACT = "opened_slot_line_id"
UNCERTAIN_LINE_FACT = "uncertain_slot_line_id"
OWNER_LINE_FACT = "owner_named_line_id"
HOLDER_LINE_FACT = "holder_line_id"
PROVISIONAL_START_FACT = "provisional_start_line_id"

type _Amounts = Counter[tuple[UUID | None, int | None, Decimal | None]]


def note_form(
    session: Session, attempt_id: UUID, number: int, shown: Collection[ShownSpool]
) -> None:
    """The owner saved this form. Also when it said the same as before: then it is one more form
    for the settlement that counts already."""
    row = _row(session, attempt_id, number)
    form = [_stored(one) for one in shown]
    named = {
        (one.spool_id, one.channel)
        for one in shown
        if one.spool_id is not None and one.named_without_grams
    }
    if named:
        _claim_open_lines(session, attempt_id, named)

    if form not in row.forms_shown:
        row.forms_shown = [*row.forms_shown, form]

    session.flush()


def _claim_open_lines(
    session: Session, attempt_id: UUID, named: set[tuple[UUID, int | None]]
) -> None:
    """A repeat or a correction of another line keeps the original line ID."""
    for line in session.scalars(
        select(SettlementLine).where(
            SettlementLine.attempt_id == attempt_id,
            SettlementLine.superseded_by_id.is_(None),
            SettlementLine.spool_id.in_({spool_id for spool_id, _ in named}),
            SettlementLine.grams.is_(None),
        )
    ):
        if (line.spool_id, line.channel) not in named:
            continue
        origin = session.get_one(SettlementRow, line.settlement_id)
        own = {OWNER_LINE_FACT: str(line.id)}
        if own in origin.opened_lines:
            continue

        kept = [
            fact
            for fact in origin.opened_lines
            if fact.get(UNCERTAIN_LINE_FACT) != str(line.id)
            and fact.get(SLOT_LINE_FACT) != str(line.id)
        ]
        origin.opened_lines = [*kept, own]


def owner_named(origin: SettlementRow, line: SettlementLine) -> bool:
    """Only the owner can release an independently entered unknown amount."""
    if {OWNER_LINE_FACT: str(line.id)} in origin.opened_lines:
        return True

    # Before the mark existed, an extra named line outside the reported slots could
    # only come from the owner. Never infer a slot opening for that old answer.
    return line.spool_id is not None and any(
        "named_without_grams" not in place
        and place.get("slot_kind") is None
        and place.get("channel") == line.channel
        and place.get("spool_id") == str(line.spool_id)
        for form in origin.forms_shown
        for place in form
    )


def carry_line_facts(previous: SettlementLine, new: SettlementLine, row: SettlementRow) -> None:
    """Renumbering a feeder doesn't change who supplied the line or how its start was known."""
    carried = []
    for fact in previous.booking.opened_lines:
        for key in (OWNER_LINE_FACT, SLOT_LINE_FACT, UNCERTAIN_LINE_FACT, PROVISIONAL_START_FACT):
            if fact.get(key) == str(previous.id):
                carried.append({**fact, key: str(new.id)})
    if carried:
        row.opened_lines = [*row.opened_lines, *carried]


def can_close_question(
    line: SettlementLine, *, provisional: bool, whole_print_move: bool = False
) -> bool:
    """A corrected slot can rule out a generated question or give it a whole-print answer.

    An earlier form naming both spools, or a definite split across them, is independent
    evidence. Its unknown part still counts when the other line moves.
    """
    row = line.booking
    if row is None or line.grams is not None or line.after_weigh_in_g is not None:
        return False
    if owner_named(row, line) or (provisional and line.id not in uncertain_line_ids((row,))):
        return False
    if whole_print_move:
        return not row.forms_shown and line.id not in slot_line_ids((row,))
    return True


def can_recover_opening(origin: SettlementRow, line: SettlementLine) -> bool:
    """An old form can't distinguish an omission from an explicit unknown. Keep it safe."""
    if owner_named(origin, line):
        return False

    return all(
        place.get("named_without_grams") is False
        for form in origin.forms_shown
        for place in form
        if place["spool_id"] == str(line.spool_id)
    )


def note_booked_again(
    session: Session, attempt_id: UUID, number: int, lines: Iterable[UsageLine]
) -> None:
    """The app books what was taken back before, such as after an undone merge. The owner said it
    in the forms of that time, so those count and not the slots of today."""
    taken_back, found = _last_taken_back(session, attempt_id, number, lines)

    if taken_back is not None and found:
        again = _row(session, attempt_id, number)
        again.forms_shown = [form for row in found for form in row.forms_shown]
        again.opened_lines = [
            *again.opened_lines,
            *(
                line
                for row in found
                for line in row.opened_lines
                if not {
                    SLOT_LINE_FACT,
                    UNCERTAIN_LINE_FACT,
                    OWNER_LINE_FACT,
                    HOLDER_LINE_FACT,
                    PROVISIONAL_START_FACT,
                    "replacement_id",
                }.intersection(line)
            ),
        ]
        uncertain_ids = uncertain_line_ids(found)
        prior_ids = slot_line_ids(found) | uncertain_ids
        marks = {
            (UUID(fact[key]), key)
            for row in found
            for fact in row.opened_lines
            for key in (OWNER_LINE_FACT, HOLDER_LINE_FACT)
            if key in fact
        }
        marked_ids = prior_ids | {line_id for line_id, _ in marks}

        if marked_ids:
            tracked = {
                (line.spool_id, line.channel): line.id
                for line in session.scalars(
                    select(SettlementLine).where(
                        SettlementLine.superseded_by_id == taken_back.id,
                        SettlementLine.id.in_(marked_ids),
                    )
                )
            }
            active = session.scalars(
                select(SettlementLine).where(
                    SettlementLine.attempt_id == attempt_id,
                    SettlementLine.superseded_by_id.is_(None),
                )
            )
            openings = []
            for line in active:
                previous = tracked.get((line.spool_id, line.channel))
                for line_id, key in marks:
                    fact = {key: str(line.id)}
                    if previous == line_id and fact not in again.opened_lines:
                        again.opened_lines = [*again.opened_lines, fact]
                if previous in prior_ids:
                    openings.append((line, previous in uncertain_ids))
            note_slot_line_origins(session, openings)

        session.flush()


def uncertain_line_ids(rows: Iterable[SettlementRow]) -> set[UUID]:
    """The actual lines opened by uncertainty, including those from an omitted form field.

    Old slot edits tagged any unanswered line they found. An older tag on a form settlement
    alone is insufficient evidence that the slot added the line.
    """
    return {
        UUID(line[UNCERTAIN_LINE_FACT])
        for row in rows
        for line in row.opened_lines
        if UNCERTAIN_LINE_FACT in line and (line.get("recorded_at_booking") or not row.forms_shown)
    }


def slot_line_ids(rows: Iterable[SettlementRow]) -> set[UUID]:
    """The actual lines opened by a definite slot change."""
    return {
        UUID(line[SLOT_LINE_FACT])
        for row in rows
        for line in row.opened_lines
        if SLOT_LINE_FACT in line
    }


def note_slot_line_origins(session: Session, lines: Iterable[tuple[SettlementLine, bool]]) -> None:
    """Record the exact open line that the slots supplied, and whether its start is uncertain."""
    for line, from_uncertainty in lines:
        if line.grams is not None or line.after_weigh_in_g is not None:
            continue

        row = session.get_one(SettlementRow, line.settlement_id)
        fact = (
            {UNCERTAIN_LINE_FACT: str(line.id), "recorded_at_booking": True}
            if from_uncertainty
            else {SLOT_LINE_FACT: str(line.id)}
        )

        if fact not in row.opened_lines:
            row.opened_lines = [*row.opened_lines, fact]

    session.flush()


def taken_back_at(
    session: Session, attempt_id: UUID, number: int, lines: Iterable[UsageLine]
) -> datetime | None:
    """When these lines, which settlement ``number`` books again, were taken back. None: never."""
    taken_back, _ = _last_taken_back(session, attempt_id, number, lines)

    return None if taken_back is None else taken_back.created_at


def _last_taken_back(
    session: Session, attempt_id: UUID, number: int, lines: Iterable[UsageLine]
) -> tuple[SettlementRow | None, list[SettlementRow]]:
    """The settlement before ``number`` that took these lines back, and those that counted until
    then."""
    wanted = _amounts(lines)
    stretch: list[SettlementRow] = []
    found: tuple[SettlementRow | None, list[SettlementRow]] = (None, [])

    for row in _rows(session, attempt_id):
        if row.number >= number:
            break

        if row.void_reason is None:
            stretch.append(row)
            continue

        taken_back = session.scalars(
            select(SettlementLine).where(SettlementLine.superseded_by_id == row.id)
        )

        # The newest one counts.
        if _amounts(taken_back) == wanted:
            found = (row, stretch)

        stretch = []

    return found


def note_opened(
    session: Session, attempt_id: UUID, number: int, lines: Sequence[dict[str, Any]]
) -> None:
    """The lines that the slots opened in what was booked again."""
    row = _row(session, attempt_id, number)
    row.opened_lines = [*row.opened_lines, *lines]
    session.flush()


def opened_after(session: Session, change_id: UUID) -> list[dict[str, Any]]:
    """The lines that were opened because of this slot change or its undo, when the print was booked
    again."""
    return [
        line
        for row in _rows_opened_after(session, change_id)
        for line in row.opened_lines
        if line.get(CHANGE_FACT) == str(change_id)
    ]


def drop_opened_after(session: Session, change_id: UUID) -> None:
    """The change is undone or put back now, so these lines no longer belong there."""
    for row in _rows_opened_after(session, change_id):
        row.opened_lines = [
            line for line in row.opened_lines if line.get(CHANGE_FACT) != str(change_id)
        ]

    session.flush()


def _rows_opened_after(session: Session, change_id: UUID) -> Sequence[SettlementRow]:
    return session.scalars(
        select(SettlementRow)
        .where(SettlementRow.opened_lines.contains([{CHANGE_FACT: str(change_id)}]))
        .order_by(SettlementRow.attempt_id, SettlementRow.number)
    ).all()


def opened_when_booked_again(session: Session, interval_id: UUID) -> list[dict[str, Any]]:
    """Those of this row of a slot, of prints that weren't taken back since."""
    rows = session.scalars(
        select(SettlementRow)
        .where(SettlementRow.opened_lines.contains([{"interval_id": str(interval_id)}]))
        .order_by(SettlementRow.attempt_id, SettlementRow.number)
    ).all()

    return [
        line
        for row in rows
        if row in since_taken_back(_rows(session, row.attempt_id))
        for line in row.opened_lines
        if line.get("interval_id") == str(interval_id)
    ]


def has_form(session: Session, attempt_id: UUID) -> bool:
    """Whether it is known what the owner had in a form about what counts now."""
    return any(row.forms_shown for row in since_taken_back(_rows(session, attempt_id)))


def was_answered(
    session: Session,
    attempt_id: UUID,
    slot: tuple[str, int | None],
    spool_id: UUID | None,
    *,
    beside: UUID | None,
) -> bool:
    """Whether the owner had their say about this spool in a print that also used ``beside``.
    None: beside any other spool of the slot.

    Only forms from after everything was last taken back count.
    """
    forms = [
        form for row in since_taken_back(_rows(session, attempt_id)) for form in row.forms_shown
    ]

    def has_other(form: Sequence[dict[str, Any]]) -> bool:
        shown = [_read(one) for one in form]

        if beside is not None:
            return any(one.spool_id == beside for one in shown)

        return any(one.spool_id != spool_id and _is_of_slot(one, slot) for one in shown)

    return any(_has_answer(form, slot, spool_id) and has_other(form) for form in forms)


def answered_beside_another(
    rows: Iterable[SettlementRow], slot: tuple[str | None, int | None]
) -> set[UUID]:
    """The spools for which a saved form gave grams beside another spool of this slot."""
    answered: set[UUID] = set()

    for row in rows:
        for form in row.forms_shown:
            shown = [_read(one) for one in form]
            in_slot = {
                one.spool_id
                for one in shown
                if one.channel == slot[1] and one.slot_kind in (None, slot[0])
            }
            answered.update(
                one.spool_id
                for one in shown
                if one.spool_id is not None and one.is_answered and in_slot - {one.spool_id}
            )

    return answered


def answers_about(session: Session, attempt_id: UUID, spool_id: UUID) -> set[bool]:
    """Of every form that had this spool, whether it had grams for it. Empty: no form had it, so a
    line about it can only come from the app."""
    return {
        shown.is_answered
        for row in since_taken_back(_rows(session, attempt_id))
        for form in row.forms_shown
        for shown in map(_read, form)
        if shown.spool_id == spool_id
    }


def is_gap_answered(rows: Iterable[SettlementRow], slot: tuple[str, int | None]) -> bool:
    """The same for the unknown spool of a slot, whatever the print used beside it. ``rows``: since
    everything was last taken back."""
    return any(_has_answer(form, slot, None) for row in rows for form in row.forms_shown)


def spools_named_first(rows: Iterable[SettlementRow]) -> set[UUID | None] | None:
    """Those in the first form that the owner saved. A spool that only a later form had can have
    joined by the slots. None: nobody knows what a form showed. ``rows``: as for
    ``is_gap_answered``."""
    first = next((form for row in rows for form in row.forms_shown), None)

    return None if first is None else {one.spool_id for one in map(_read, first)}


def _has_answer(
    form: Sequence[dict[str, Any]], slot: tuple[str, int | None], spool_id: UUID | None
) -> bool:
    """A spool is the same one in every slot. "Unknown spool" is another one in each."""
    return any(
        one.is_answered
        and one.spool_id == spool_id
        and (spool_id is not None or _is_of_slot(one, slot))
        for one in map(_read, form)
    )


def _is_of_slot(shown: ShownSpool, slot: tuple[str, int | None]) -> bool:
    """A form that is filled in before the print is known has only the number of the slot."""
    slot_kind, channel = slot

    return shown.channel == channel and shown.slot_kind in (None, slot_kind)


def _rows(session: Session, attempt_id: UUID) -> Sequence[SettlementRow]:
    return session.scalars(
        select(SettlementRow)
        .where(SettlementRow.attempt_id == attempt_id)
        .order_by(SettlementRow.number)
    ).all()


def since_taken_back(rows: Iterable[SettlementRow]) -> list[SettlementRow]:
    """``rows``: the settlements of one print, by number."""
    since: list[SettlementRow] = []

    for row in rows:
        since = [] if row.void_reason is not None else [*since, row]

    return since


def _row(session: Session, attempt_id: UUID, number: int) -> SettlementRow:
    return session.scalars(
        select(SettlementRow).where(
            SettlementRow.attempt_id == attempt_id, SettlementRow.number == number
        )
    ).one()


def _amounts(lines: Iterable[UsageLine | SettlementLine]) -> _Amounts:
    return Counter((line.spool_id, line.channel, line.grams) for line in lines)


def _stored(shown: ShownSpool) -> dict[str, Any]:
    return {
        "spool_id": None if shown.spool_id is None else str(shown.spool_id),
        "slot_kind": shown.slot_kind,
        "channel": shown.channel,
        "is_answered": shown.is_answered,
        "named_without_grams": shown.named_without_grams,
    }


def _read(stored: dict[str, Any]) -> ShownSpool:
    spool_id, slot_kind, channel = stored["spool_id"], stored["slot_kind"], stored["channel"]

    return ShownSpool(
        None if spool_id is None else UUID(str(spool_id)),
        None if slot_kind is None else SlotKind(str(slot_kind)),
        None if channel is None else int(channel),
        stored["is_answered"],
        named_without_grams=stored.get("named_without_grams", False),
    )

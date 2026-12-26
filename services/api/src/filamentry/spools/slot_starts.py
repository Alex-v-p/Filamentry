"""Since when something is in a slot, and what was there when that turns out to be later."""

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.core.clock import utc_now
from filamentry.core.errors import InvalidInputError
from filamentry.spools import history
from filamentry.spools.contracts import SlotChange, SlotStart
from filamentry.spools.inputs import past_instant
from filamentry.spools.models import SlotInterval, Spool

# --- What the owner says -------------------------------------------------------------------------


def stated_moment(change: SlotChange) -> datetime:
    """On the clock of the printer. "I don't know" counts from the moment of saving."""
    now = change.now or utc_now()

    if change.since_unknown and change.since is not None:
        raise InvalidInputError("Give the time, or say that you don't know it.")

    return past_instant(change.since, now)


def start_given(change: SlotChange) -> SlotStart:
    if change.since_unknown:
        return SlotStart.UNKNOWN

    return SlotStart.JUST_NOW if change.since is None else SlotStart.ENTERED


def starts_later(current: SlotInterval, change: SlotChange, since: datetime) -> bool:
    """The same content, but it only went in after the moment that was said."""
    return current.spool_id == change.spool_id and current.loaded_from < since


def says_the_same(current: SlotInterval, change: SlotChange, since: datetime) -> bool:
    """Whether the owner says nothing new about the start of what is in the slot already.

    "Just now" is only the first choice in the form, so it doesn't correct an earlier answer.
    """
    given = start_given(change)

    if given is SlotStart.JUST_NOW:
        return True

    is_same_time = given is SlotStart.UNKNOWN or current.loaded_from == since

    return current.start_given == given and is_same_time


# --- What was there before -----------------------------------------------------------------------


def would_have_stayed_until(
    session: Session, before: SlotInterval, current: SlotInterval, since: datetime
) -> datetime:
    """Until when ``before`` was in the slot, if ``current`` only went in at ``since``.

    The history tells what the owner had said until then: the slot can also have been set to
    unknown at the very moment at which the next content went in.
    """
    assert before.loaded_until is not None  # noqa: S101 - something came after it
    until: datetime | None = before.loaded_until
    # Two empty rows never follow each other, so one of them has a spool.
    about = before.spool_id or current.spool_id
    row_id: UUID | None = current.id

    # A start that was corrected before replaced another row, which has the older answer.
    while about is not None and row_id is not None:
        entry = history.entry_of_slot_content(session, about, row_id)

        if entry is None or str(before.id) not in entry.facts["ended_intervals"]:
            break

        said_until = entry.facts["ended_intervals"][str(before.id)]["until"]
        until = None if said_until is None else datetime.fromisoformat(said_until)
        row_id = _replaced_start(session, entry.facts["voided_intervals"], current)

    ends = [since] if until is None else [since, until]

    if before.spool_id is not None:
        ends += _left_since(session, before)

    return max(before.loaded_until, min(ends))


def _replaced_start(
    session: Session, voided_ids: Sequence[str], current: SlotInterval
) -> UUID | None:
    """The row with the same content and an earlier answer about its start."""
    return session.scalar(
        select(SlotInterval.id).where(
            SlotInterval.id.in_([UUID(row_id) for row_id in voided_ids]),
            SlotInterval.printer_id == current.printer_id,
            SlotInterval.slot_kind == current.slot_kind,
            SlotInterval.channel.is_not_distinct_from(current.channel),
            SlotInterval.spool_id.is_not_distinct_from(current.spool_id),
        )
    )


def _left_since(session: Session, row: SlotInterval) -> list[datetime]:
    """When the spool of this row went in another place. One that is used up by now didn't stay any
    longer than was said: a print can't move to it."""
    assert row.spool_id is not None and row.loaded_until is not None  # noqa: S101 - by the caller

    if session.get_one(Spool, row.spool_id).retired_at is not None:
        return [row.loaded_until]

    return list(
        session.scalars(
            select(SlotInterval.loaded_from).where(
                SlotInterval.spool_id == row.spool_id,
                SlotInterval.voided_at.is_(None),
                SlotInterval.loaded_from >= row.loaded_until,
            )
        )
    )

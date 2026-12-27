"""The one line that says what to do next: the first that applies (D5, "Headline")."""

from dataclasses import dataclass
from datetime import date, datetime

from filamentry.planner.schemas_follow import HeadlineCode


@dataclass(frozen=True)
class HeadlineFacts:
    now: datetime
    today: date
    # Something lies on the bed, or prints. Empty only counts when the last print is confirmed.
    bed_is_empty: bool
    # Contact with the printer was lost, or the app knows of no print at all.
    bed_is_uncertain: bool
    has_clock_times: bool
    # Plates that haven't started.
    to_print: int
    # The next one is the repeat of a test, and its new slice isn't there.
    next_waits_for_slice: bool
    # The first moment that something can be done, and its local day. None: nothing to do.
    needed_at: datetime | None
    needed_on: date | None


def headline_code(facts: HeadlineFacts) -> HeadlineCode:
    if not facts.has_clock_times:
        return HeadlineCode.NO_CLOCK_TIMES

    if facts.bed_is_empty and facts.to_print == 0:
        return HeadlineCode.ALL_PRINTED

    # Without any time for it, the slice is all that can be done.
    if facts.needed_at is None:
        is_waiting = facts.next_waits_for_slice
        return HeadlineCode.ADD_SLICE if is_waiting else HeadlineCode.NO_CLOCK_TIMES

    if facts.needed_at <= facts.now:
        if not facts.bed_is_empty:
            return HeadlineCode.TAKE_IT_OFF

        if facts.next_waits_for_slice:
            return HeadlineCode.ADD_SLICE

        return HeadlineCode.CHECK_BED if facts.bed_is_uncertain else HeadlineCode.START_NOW

    if facts.needed_on == facts.today:
        return HeadlineCode.BE_BACK_TODAY

    return HeadlineCode.BE_BACK_LATER

"""The times of a print that was logged by hand. Those of an observed print are the printer's."""

from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.printer import signals, slots_reported
from filamentry.printer.models import Attempt, Printer
from filamentry.printer.results import is_by_hand
from filamentry.printer.saved_form import PrintTimes
from filamentry.printer.schemas import MAX_ELAPSED_S

_RUNNING_START_SKEW = timedelta(minutes=5)


def present_for(session: Session, *, is_demo: bool, printer: Printer | None) -> datetime:
    """ "Now" for a print logged by hand: a demo print has the time of the recording."""
    if not is_demo:
        return utc_now()

    if printer is not None and printer.simulated:
        return signals.furthest_reached(printer)

    return slots_reported.demo_moment(session) or utc_now()


def check(
    times: PrintTimes,
    now: datetime,
    *,
    is_running: bool,
    allow_running_start_skew: bool = False,
) -> None:
    latest_start = now + _RUNNING_START_SKEW if is_running and allow_running_start_skew else now

    if (times.started_at is not None and times.started_at > latest_start) or (
        times.ended_at is not None and times.ended_at > now
    ):
        raise InvalidInputError("A print cannot be logged in the future.", code="in_the_future")

    if times.started_at and times.ended_at and times.ended_at < times.started_at:
        raise InvalidInputError(
            "The print cannot end before it started.", code="ends_before_it_starts"
        )

    # A mistyped year, for example. A running print is measured up to now.
    ended_at = times.ended_at or (now if is_running else None)

    if times.started_at and ended_at:
        length_s = (ended_at - times.started_at).total_seconds()

        if length_s > MAX_ELAPSED_S:
            raise InvalidInputError("Check the times: that print would have taken over a month.")


def length_of(times: PrintTimes) -> int | None:
    """Unknown with only one of the two."""
    if times.started_at is None or times.ended_at is None:
        return None

    return int((times.ended_at - times.started_at).total_seconds())


def times_as_entered(attempt: Attempt) -> PrintTimes:
    """Without an end, ``ended_by`` only says when it was logged."""
    return PrintTimes(attempt.started_at, attempt.ended_after)


def change(session: Session, attempt: Attempt, times: PrintTimes) -> bool:
    """False: they are the same. The caller settles the usage again at the new end."""
    if times == times_as_entered(attempt):
        return False

    if not is_by_hand(attempt):
        raise ConflictError(
            "The printer reported these times, so they can't be changed.",
            code="printer_reported_it",
        )

    is_running = attempt.ended_by is None
    check(times, _now(session, attempt), is_running=is_running and times.ended_at is None)
    attempt.started_at = times.started_at
    attempt.ended_after = times.ended_at
    attempt.elapsed_s = length_of(times)

    if times.ended_at is not None:
        attempt.ended_by = times.ended_at
    elif not is_running:
        attempt.ended_by = attempt.logged_on_recording_at if attempt.simulated else None
        attempt.ended_by = attempt.ended_by or attempt.created_at

    session.flush()

    return True


def finished_now(session: Session, attempt: Attempt) -> PrintTimes | None:
    """Done on a manual start gives an end, unless its clock is still ahead."""
    now = _now(session, attempt)
    if attempt.started_at is not None and attempt.started_at > now:
        return None

    return PrintTimes(attempt.started_at, now)


def end_by_owner(session: Session, attempt: Attempt) -> None:
    """A retrospective outcome only establishes the latest possible end."""
    if attempt.ended_by is None:
        now = _now(session, attempt)

        if attempt.started_at is not None and attempt.started_at > now:
            raise InvalidInputError(
                "Correct the start time before saving the result. It is still in the future.",
                code="in_the_future",
            )

        attempt.ended_by = now


def _now(session: Session, attempt: Attempt) -> datetime:
    printer = session.get(Printer, attempt.printer_id) if attempt.printer_id else None

    return present_for(session, is_demo=attempt.simulated, printer=printer)

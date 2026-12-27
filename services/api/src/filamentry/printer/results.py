"""How a print went: what the printer reported, what the owner said, and which of the two counts.

``Attempt.state`` is what the printer said and ``Attempt.owner_result`` what the owner says. A print
logged by hand has no printer to contradict, so its state follows the owner.
"""

from sqlalchemy.orm import Session

from filamentry.core.signals import SignalState
from filamentry.printer import signals
from filamentry.printer.config import get_printer_settings
from filamentry.printer.contracts import (
    AttemptOrigin,
    AttemptState,
    OwnerResult,
    PrintEnd,
    PrinterStatus,
)
from filamentry.printer.models import Attempt, Printer

STATE_OF_RESULT = {
    OwnerResult.GOOD: AttemptState.SUCCEEDED,
    # Counts as good in lists and totals; the pieces say how many were.
    OwnerResult.PARTLY_GOOD: AttemptState.SUCCEEDED,
    OwnerResult.FAILED: AttemptState.FAILED,
    OwnerResult.CANCELLED: AttemptState.CANCELLED,
    OwnerResult.UNKNOWN: AttemptState.ENDED_UNKNOWN,
}

RESULT_OF_STATE = {
    AttemptState.SUCCEEDED: OwnerResult.GOOD,
    AttemptState.FAILED: OwnerResult.FAILED,
    AttemptState.CANCELLED: OwnerResult.CANCELLED,
    AttemptState.ENDED_UNKNOWN: OwnerResult.UNKNOWN,
}

_GOING_ON = (PrinterStatus.PREPARING, PrinterStatus.PRINTING, PrinterStatus.PAUSED)


def outcome_of(attempt: Attempt) -> AttemptState:
    """The outcome that counts: the owner's, else what was reported."""
    if attempt.state == AttemptState.RUNNING or attempt.owner_result is None:
        return AttemptState(attempt.state)

    return STATE_OF_RESULT[OwnerResult(attempt.owner_result)]


def counts_for_library(attempt: Attempt) -> bool:
    """Whether the library hears about it: only a result that the owner knows, or old history.
    Never a print that is hidden, whatever it says."""
    if attempt.removed_at is not None or attempt.merged_into_id is not None:
        return False

    if attempt.origin == AttemptOrigin.IMPORTED:
        return True

    return says_how_it_went(attempt.owner_result)


def says_how_it_went(owner_result: str | None) -> bool:
    """Not without a result, and not with "Don't know yet"."""
    return owner_result not in (None, OwnerResult.UNKNOWN)


def is_counted(attempt: Attempt) -> bool:
    """Whether something of it is booked or counted. Not a result that only waits."""
    return attempt.owner_result is not None or attempt.usage_confirmed


def is_by_hand(attempt: Attempt) -> bool:
    return attempt.origin == AttemptOrigin.MANUAL


def end_of(session: Session, attempt: Attempt) -> PrintEnd:
    """Whether it still prints. ``not_known``: contact was lost while it did."""
    if attempt.state != AttemptState.RUNNING:
        return PrintEnd.ENDED

    # Entered by the owner as "Still printing": there is no status to lose.
    if attempt.observed_job_id is None or attempt.printer_id is None:
        return PrintEnd.RUNNING

    printer = session.get_one(Printer, attempt.printer_id)

    if not printer.configured or printer.paused:
        return PrintEnd.NOT_KNOWN

    status = signals.read_signal(
        printer, "status", signals.printer_now(printer), get_printer_settings(), supported=True
    )
    is_reported = status.state is SignalState.FRESH and status.value in _GOING_ON

    return PrintEnd.RUNNING if is_reported else PrintEnd.NOT_KNOWN

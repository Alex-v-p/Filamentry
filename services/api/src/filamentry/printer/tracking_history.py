"""What the history says about a print that the printer reported: that it began and that it ended.

The printer did it, at the time of the look that showed it. The dedupe keys make a repeated look a
no-op.
"""

from datetime import datetime

from sqlalchemy.orm import Session

from filamentry.activity.contracts import ActivityOutcome
from filamentry.activity.sentences import change
from filamentry.printer import history, history_text
from filamentry.printer.contracts import AttemptState, StartKnown
from filamentry.printer.history import PRINTER, About
from filamentry.printer.history_reservations import Reservations
from filamentry.printer.history_subject import subject_of
from filamentry.printer.history_text import SeenEnd
from filamentry.printer.models import Attempt
from filamentry.printer.print_identity import Start

_RESULTS = {
    AttemptState.FAILED: ActivityOutcome.FAILED,
    AttemptState.CANCELLED: ActivityOutcome.CANCELLED,
}


def _not_yet_at(start: Start) -> datetime | None:
    """The last moment before it began, as far as anybody knows. None: it already printed."""
    if start.start_is is StartKnown.ALREADY_PRINTING:
        return None

    return start.after or start.at


def record_start(session: Session, attempt: Attempt, start: Start) -> None:
    subject = subject_of(session, attempt)

    history.log(
        session,
        PRINTER,
        "attempt.observed",
        attempt,
        About(subject),
        history_text.print_started(
            PRINTER, subject, seen_at=start.at, not_yet_at=_not_yet_at(start)
        ),
        result=ActivityOutcome.SEEN,
        occurred_at=start.at,
        dedupe_key=f"attempt.observed:{attempt.id}",
    )


def record_end(session: Session, attempt: Attempt, end: SeenEnd) -> None:
    subject = subject_of(session, attempt)
    reservations = Reservations(kept=history.reserved_for(session, attempt.planned_run_id))

    history.log(
        session,
        PRINTER,
        "attempt.state_changed",
        attempt,
        About(subject, reservations.spools, history.planned_run(session, attempt)),
        history_text.print_ended(subject, end, reservations),
        changes={"state": change(AttemptState.RUNNING.value, end.state.value)},
        ends_undo=history.changed(history.outcome(attempt.id)),
        # D9: a print that was cancelled or failed has that result; any other end was only seen.
        result=_RESULTS.get(end.state, ActivityOutcome.SEEN),
        occurred_at=end.at,
        dedupe_key=f"attempt.state_changed:{attempt.id}:{end.state}",
    )

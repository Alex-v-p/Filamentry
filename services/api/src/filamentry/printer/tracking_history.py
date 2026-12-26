"""What the history says about a print that the printer reported: that it began and that it ended.

The printer did it, at the time of the look that showed it. The dedupe keys make a repeated look a
no-op.
"""

from datetime import datetime

from sqlalchemy.orm import Session

from filamentry.activity.contracts import ActivityOutcome
from filamentry.activity.sentences import change
from filamentry.imports.contracts import MatchCandidate
from filamentry.printer import history, history_text
from filamentry.printer.contracts import AttemptState, PrinterObservation
from filamentry.printer.history import PRINTER, About
from filamentry.printer.history_reservations import Reservations
from filamentry.printer.history_subject import subject_of, subject_on_plate
from filamentry.printer.history_text import SeenEnd
from filamentry.printer.models import Attempt

_RESULTS = {
    AttemptState.FAILED: ActivityOutcome.FAILED,
    AttemptState.CANCELLED: ActivityOutcome.CANCELLED,
}


def record_start(
    session: Session,
    attempt: Attempt,
    exact: MatchCandidate | None,
    observation: PrinterObservation,
    not_yet_at: datetime | None,
) -> None:
    """``exact``: the plate that it is about to be linked to. ``not_yet_at``: see the words."""
    subject = subject_of(session, attempt)

    if exact is not None:
        subject = subject_on_plate(session, attempt, exact.plate_id)

    history.log(
        session,
        PRINTER,
        "attempt.observed",
        attempt,
        About(subject),
        history_text.print_started(
            PRINTER,
            subject,
            seen_at=observation.observed_at,
            not_yet_at=None if observation.start_unseen else not_yet_at,
            is_linked=exact is not None,
        ),
        result=ActivityOutcome.SEEN,
        occurred_at=observation.observed_at,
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

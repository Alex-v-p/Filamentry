"""Booking a result that waited, once the last question about its print is answered or gone.

It goes through ``completion.confirm`` like every other result, so it is booked by the same rules.
"""

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.core.errors import DomainError
from filamentry.printer import completion, same_print
from filamentry.printer.completion_history import Confirmed
from filamentry.printer.contracts import WaitingBecause
from filamentry.printer.form_places import NOTHING_ASKED
from filamentry.printer.models import Attempt
from filamentry.printer.saved_form import WaitingForm, keep_form, submitted, waiting_form
from filamentry.printer.waiting import something_came_up


def release(
    session: Session,
    actor: Actor,
    attempt: Attempt,
    request_key: str,
    *,
    record_event: bool = False,
) -> Confirmed | None:
    """Books a result that waited for the answer. None: nothing is booked, now or at all.

    ``record_event`` False: the caller names what was booked in its own entry.
    Requires the locks on the print, its planned run and every spool.
    """
    form = waiting_form(attempt, editable=True)

    if form is None or attempt.waiting_because != WaitingBecause.SAME_PRINT:
        return None

    # Another question is still open: nothing changes until the last one is answered or gone.
    if same_print.open_questions(session, attempt):
        return None

    if something_came_up(session, attempt, form):
        attempt.waiting_because = WaitingBecause.CHANGED
        return None

    return book_kept_form(session, actor, attempt, form, request_key, record_event=record_event)


def book_kept_form(
    session: Session,
    actor: Actor,
    attempt: Attempt,
    form: WaitingForm,
    request_key: str,
    *,
    record_event: bool = False,
) -> Confirmed | None:
    """Confirms it as it was saved. When that is refused, nothing of it is booked and it waits for
    the owner: the app never guesses another answer."""
    try:
        with session.begin_nested(), submitted(attempt, form.as_confirmation()) as answer:
            return completion.confirm(
                session,
                actor,
                attempt,
                answer,
                request_key,
                record_event=record_event,
                # They were completed when they were saved.
                places=NOTHING_ASKED,
            )
    except DomainError:
        session.refresh(attempt)
        keep_form(attempt, form, WaitingBecause.CHANGED)

        return None

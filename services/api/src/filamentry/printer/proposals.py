"""Keep answers that conflict with live telemetry or a possible duplicate for reconciliation."""

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.core.errors import InvalidInputError
from filamentry.printer import filament_use, line_origins, pieces, results, same_print, waiting
from filamentry.printer.answers import answers_of
from filamentry.printer.completion_history import Confirmed, record_confirmed
from filamentry.printer.contracts import AttemptState, WaitingBecause
from filamentry.printer.models import Attempt
from filamentry.printer.photos import attach_photo
from filamentry.printer.saved_form import Confirmation, WaitingForm, waiting_form


def keep_if_disputed(session: Session, actor: Actor, attempt: Attempt, form: Confirmation) -> bool:
    """A provisional answer never changes the reported state, copies or settlement."""
    if not form.patch or form.is_only_an_addition or results.is_counted(attempt):
        return False

    running = attempt.state == AttemptState.RUNNING
    live = running and (not results.is_by_hand(attempt) or not form.result_given)
    others = same_print.open_questions(session, attempt)
    if not live and not (others and same_print.must_answer_first(attempt, others)):
        return False

    if form.times is not None or form.elapsed_s is not None:
        raise InvalidInputError("The printer reports these times. Leave the times unchanged.")

    filament_use.lock_spools(session, attempt.planned_run_id)
    before = answers_of(session, attempt)
    previous = waiting_form(attempt)
    lines = form.lines if form.lines is not None or previous is None else previous.lines
    parts = form.contents
    if previous and previous.result == form.result and not parts:
        parts = previous.contents
    pieces.check(session, attempt, parts)
    line_origins.check(session, attempt, lines or ())
    if form.notes is not None:
        attempt.notes = form.notes if form.notes.strip() else None
    if form.photo is not None:
        attach_photo(session, attempt, form.photo)

    result = form.result
    if not form.result_given:
        if previous is not None:
            result = previous.result
        elif running:
            result = None

    waiting.keep_waiting(
        session,
        attempt,
        WaitingForm(
            result,
            parts,
            lines,
            before_the_end=live,
        ),
        WaitingBecause.CHANGED if live else WaitingBecause.SAME_PRINT,
        needs_owner=live,
    )
    record_confirmed(
        session,
        actor,
        attempt,
        Confirmed(before, answers_of(session, attempt), says_how_it_went=True, is_waiting=True),
    )
    return True

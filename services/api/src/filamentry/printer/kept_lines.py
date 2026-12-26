"""Saving a form whose filament lines were saved before and aren't counted yet.

A request that says nothing about the lines, such as one with other times, never loses them, and
never books them for the owner when something came up since (D6, I367).
"""

from dataclasses import dataclass, replace

from sqlalchemy.orm import Session

from filamentry.printer import same_print, waiting
from filamentry.printer.contracts import WaitingBecause
from filamentry.printer.models import Attempt
from filamentry.printer.saved_form import Confirmation, WaitingForm, waiting_form


@dataclass(frozen=True)
class KeptLines:
    """A form that waits, when this request says nothing about its filament lines."""

    form: WaitingForm
    because: WaitingBecause
    # As it was before this request changed anything.
    needs_owner: bool
    has_new_result: bool

    @classmethod
    def of(cls, session: Session, attempt: Attempt, request: Confirmation) -> KeptLines | None:
        form = waiting_form(attempt)

        if form is None or attempt.waiting_because is None or request.lines is not None:
            return None

        # A note or a photo leaves the form as it is.
        if request.is_only_an_addition and request.times is None:
            return None

        return cls(
            form,
            WaitingBecause(attempt.waiting_because),
            waiting.only_owner_can_book(session, attempt, form, attempt.waiting_because),
            has_new_result=request.result is not None or bool(request.contents),
        )


def why_it_waits(
    session: Session, attempt: Attempt, kept: KeptLines | None
) -> WaitingBecause | None:
    """Why this result can't be counted now. None: it can.

    ``kept``: its lines are those that were saved before. They are booked without the owner only
    when the last question is gone and nothing came up since.
    """
    if waiting.has_to_wait(session, attempt):
        return WaitingBecause.SAME_PRINT

    if kept is None:
        return None

    if kept.because != WaitingBecause.SAME_PRINT:
        # A result alone says enough when there are no grams to lose.
        is_answered = kept.has_new_result and not kept.form.lines

        return None if is_answered else kept.because

    if same_print.open_questions(session, attempt):
        return WaitingBecause.SAME_PRINT

    # The new times made the question go away, but the spool was changed since it was saved.
    if kept.needs_owner or waiting.has_other_spools(session, attempt, kept.form):
        return WaitingBecause.CHANGED

    return None


def filled_in(form: Confirmation, kept: WaitingForm) -> Confirmation:
    """What the request leaves out stays as it was saved. Pieces belong to the result that they
    were counted for."""
    is_other_result = form.result is not None and form.result != kept.result

    return replace(
        form,
        result=form.result or kept.result,
        lines=kept.lines if form.lines is None else form.lines,
        contents=form.contents or (() if is_other_result else kept.contents),
    )

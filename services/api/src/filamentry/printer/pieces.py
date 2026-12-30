"""The pieces of a print: how many came out good, whether they fit, and which result follows."""

from dataclasses import replace
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.core.clock import local_timezone, utc_now
from filamentry.core.errors import InvalidInputError
from filamentry.library import service as library
from filamentry.library.contracts import FitNote, FitResult
from filamentry.printer import results
from filamentry.printer.contents import contents_of
from filamentry.printer.contracts import AttemptState, OwnerResult, WaitingBecause
from filamentry.printer.models import Attempt, AttemptContentRow
from filamentry.printer.print_kind import is_sample_model
from filamentry.printer.saved_form import (
    Confirmation,
    ContentResult,
    keep_form,
    waiting_form,
)

# What follows from the pieces. Cancelled stays Cancelled, also with a good one.
_FOLLOWS_PIECES = (OwnerResult.GOOD, OwnerResult.PARTLY_GOOD, OwnerResult.FAILED)


def proposed_copies(state: str, copies: int) -> tuple[int | None, int | None]:
    """Good and failed copies to pre-fill. Nothing is stored until the owner confirms."""
    if state == AttemptState.SUCCEEDED:
        return copies, 0

    if state in (AttemptState.FAILED, AttemptState.CANCELLED):
        return 0, copies

    return None, None


def check(
    session: Session, attempt: Attempt, answers: tuple[ContentResult, ...]
) -> dict[UUID, AttemptContentRow]:
    rows = {row.revision_id: row for row in contents_of(session, attempt.id)}

    if len({answer.revision_id for answer in answers}) != len(answers):
        raise InvalidInputError("The same part is listed twice.", code="duplicate_part")

    for answer in answers:
        row = rows.get(answer.revision_id)

        if row is None:
            raise InvalidInputError("That part was not on this plate.")

        if (answer.good or 0) + (answer.failed or 0) > row.copies:
            raise InvalidInputError("Good and failed copies are more than the plate held.")

    return rows


def result_of(session: Session, attempt: Attempt, form: Confirmation) -> OwnerResult:
    """What the owner chose, in line with the pieces: all good is Good, some is Partly good, none is
    Failed (D6, "Result and parts follow each other")."""
    chosen = form.result

    if chosen is None and attempt.owner_result is not None:
        chosen = OwnerResult(attempt.owner_result)

    if chosen is None:
        chosen = results.RESULT_OF_STATE[AttemptState(attempt.state)]

    has_answer = any(None not in (answer.good, answer.failed) for answer in form.contents)

    # "Don't know yet" goes when the pieces have an answer.
    if form.result is None and chosen is OwnerResult.UNKNOWN and has_answer:
        chosen = OwnerResult.GOOD

    has_good = any(answer.good for answer in form.contents)
    has_failed = any(answer.failed for answer in form.contents)

    if chosen in _FOLLOWS_PIECES and has_good and has_failed:
        return OwnerResult.PARTLY_GOOD

    # A partial report with incomplete counts is evidence only for the pieces named.
    if chosen is OwnerResult.PARTLY_GOOD:
        return chosen

    if chosen in _FOLLOWS_PIECES and has_good != has_failed:
        return OwnerResult.GOOD if has_good else OwnerResult.FAILED

    return chosen


def apply(
    session: Session, attempt: Attempt, form: Confirmation, result: OwnerResult
) -> list[FitNote]:
    """Stores the counts. Returns the verdicts that are news to the library."""
    rows = check(session, attempt, form.contents)
    news = []
    today = utc_now().astimezone(local_timezone()).date()

    if result != attempt.owner_result or result is OwnerResult.UNKNOWN:
        # Never use the succeeded printer state to fill a partial plate.
        for row in rows.values():
            if result in (OwnerResult.UNKNOWN, OwnerResult.PARTLY_GOOD) or form.contents:
                row.good = row.failed = None
            elif form.patch or row.good is not None or row.failed is not None:
                # Done asserts the expected count. A legacy outcome alone supplied no counts.
                row.good, row.failed = proposed_copies(results.STATE_OF_RESULT[result], row.copies)

            if result is OwnerResult.UNKNOWN and not form.patch:
                row.fit = None

    answers = () if result is OwnerResult.UNKNOWN and not form.patch else form.contents
    for answer in answers:
        row = rows[answer.revision_id]
        if result is not OwnerResult.UNKNOWN:
            row.good = answer.good
            row.failed = answer.failed

        # A form that is saved again repeats its verdict: only a new one is news to the library,
        # where the owner may have said something else since.
        is_new = answer.fit is not None and answer.fit != (row.fit or FitResult.UNTESTED)

        if answer.fit is not None:
            row.fit = answer.fit

        if answer.fit is not None and is_new and _says_something_about(session, attempt, row):
            news.append(
                FitNote(
                    row.revision_id, answer.fit, note=None, noted_on=today, attempt_id=attempt.id
                )
            )

    session.flush()

    return news


def _says_something_about(session: Session, attempt: Attempt, row: AttemptContentRow) -> bool:
    """The fit of a demo print is only about sample models. Another model can share its plate."""
    if not attempt.simulated:
        return True

    ref = library.revision_refs(session, [row.revision_id]).get(row.revision_id)

    return ref is not None and is_sample_model(session, ref.model_id)


def follow_the_result(session: Session, attempt: Attempt) -> None:
    """A print that already has a result is linked to another plate: Good counts every piece of it
    as good, Failed and Cancelled none. Partly good and "Don't know yet" leave them open."""
    kept = waiting_form(attempt)

    if attempt.owner_result is not None:
        answers = {
            answer.revision_id: answer
            for answer in all_pieces(session, attempt, OwnerResult(attempt.owner_result))
        }

        for row in contents_of(session, attempt.id):
            if row.revision_id in answers:
                row.good = answers[row.revision_id].good
                row.failed = answers[row.revision_id].failed
    elif kept is not None and kept.result is not None:
        answered = replace(kept, contents=all_pieces(session, attempt, kept.result))
        keep_form(
            attempt,
            answered,
            None if attempt.waiting_because is None else WaitingBecause(attempt.waiting_because),
        )

    session.flush()


def all_pieces(
    session: Session, attempt: Attempt, result: OwnerResult
) -> tuple[ContentResult, ...]:
    """The usual answer for every part with this result. Empty when only the owner can tell."""
    if result not in (OwnerResult.GOOD, OwnerResult.FAILED, OwnerResult.CANCELLED):
        return ()

    state = results.STATE_OF_RESULT[result]

    return tuple(
        ContentResult(row.revision_id, *proposed_copies(state, row.copies))
        for row in contents_of(session, attempt.id)
    )


def record_fits(session: Session, actor: Actor, attempt: Attempt, verdicts: list[FitNote]) -> None:
    if not verdicts:
        return

    rows = {row.revision_id: row for row in contents_of(session, attempt.id)}
    refs = library.revision_refs(session, [fit_note.revision_id for fit_note in verdicts])

    for fit_note in verdicts:
        row = rows[fit_note.revision_id]

        # What it was before this print said anything, for taking it back.
        if row.fit_before is None and fit_note.revision_id in refs:
            row.fit_before = refs[fit_note.revision_id].fit

        # The entry of the print says it.
        library.record_fit(session, actor, fit_note, record_event=False)

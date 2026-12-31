"""Everything the result form is filled with, and the fingerprint that comes back with the save."""

from hashlib import sha256
from json import dumps

from sqlalchemy.orm import Session

from filamentry.core.errors import ConflictError
from filamentry.core.plan_port import plan
from filamentry.library import service as library
from filamentry.library.contracts import FitResult
from filamentry.printer import same_print
from filamentry.printer.contents import contents_of, known_plate
from filamentry.printer.contracts import AttemptState, PrintEnd
from filamentry.printer.form_lines import as_form_lines, draft_lines
from filamentry.printer.models import Attempt
from filamentry.printer.result_contracts import (
    EndView,
    FormLine,
    PartLine,
    ResultFormFacts,
    Said,
    SamePrintKind,
    SamePrintQuestion,
    SavedPart,
    SavedResult,
)
from filamentry.printer.results import end_of, is_by_hand, is_counted
from filamentry.printer.saved_form import WaitingForm, as_stored, saved_form, waiting_form
from filamentry.printer.schemas import UsageLineView

_SAID = {
    AttemptState.SUCCEEDED: Said.FINISHED,
    AttemptState.FAILED: Said.FAILED,
    AttemptState.CANCELLED: Said.CANCELLED,
}


def form_of(session: Session, attempt: Attempt, *, is_draft: bool = False) -> ResultFormFacts:
    """``is_draft``: a print that is being logged, of which nothing stays."""
    lines = as_form_lines(
        session, attempt, draft_lines(session, attempt, is_draft=is_draft), is_draft=is_draft
    )
    saved = _saved(saved_form(session, attempt, editable=True)) if is_counted(attempt) else None
    proposal = _saved(waiting_form(attempt, editable=True))
    # A manual start saves the selected channels. It is not a proposed verdict.
    if (
        saved is None
        and is_by_hand(attempt)
        and attempt.state == AttemptState.RUNNING
        and not attempt.waiting_because
        and proposal is not None
        and proposal.result is None
    ):
        saved, proposal = proposal, None
    plate = known_plate(session, attempt.plate_id)

    return ResultFormFacts(
        attempt_id=None if is_draft else attempt.id,
        version=None if is_draft else attempt.version,
        basis=draft_basis(session, attempt, lines)
        if is_draft
        else _fingerprint(session, attempt, lines),
        said=_what_was_said(attempt),
        end=end_view(attempt),
        parts=_parts(session, attempt),
        unrecognised_objects=list(plate.unassigned_objects) if plate else [],
        lines=lines,
        same_print=same_print_question(session, attempt),
        proposal=proposal,
        saved=saved,
        camera_picture=attempt.kept_picture_name is not None,
        can_weigh=not is_draft and not is_counted(attempt),
        is_demo=attempt.simulated,
    )


def draft_basis(session: Session, attempt: Attempt, lines: list[FormLine] | None = None) -> str:
    """Compare the proposed allocation and pieces, never an ephemeral ID or the clock."""
    if lines is None:
        lines = as_form_lines(
            session, attempt, draft_lines(session, attempt, is_draft=True), is_draft=True
        )

    facts = {
        "subject": [
            str(attempt.plate_id),
            str(attempt.logged_model_id),
            str(attempt.planned_run_id),
        ],
        "parts": sorted(
            (str(row.revision_id), row.copies) for row in contents_of(session, attempt.id)
        ),
        "lines": [
            line.model_dump(
                mode="json",
                exclude={"before_g", "suggested_g", "origin", "empty_because", "provenance"},
            )
            for line in lines
        ],
    }
    return sha256(dumps(facts, sort_keys=True).encode()).hexdigest()[:32]


def basis_of(session: Session, attempt: Attempt, lines: list[FormLine] | None = None) -> str:
    if lines is None:
        lines = as_form_lines(session, attempt, draft_lines(session, attempt))

    return _fingerprint(session, attempt, lines)


def check_basis(session: Session, attempt: Attempt, basis: str | None) -> None:
    """Refuses a form that was filled with something else than what is known now: a swap, a
    weighing, another end, a question or a result came in between. Nothing is saved then."""
    if basis is None or basis == basis_of(session, attempt):
        return

    raise ConflictError(
        "Something changed since this form was opened. Look at it once more.",
        code="form_changed",
        context={"form": form_of(session, attempt).model_dump(mode="json")},
    )


def _fingerprint(session: Session, attempt: Attempt, lines: list[FormLine]) -> str:
    """What the owner relied on. Amounts that only stand beside the fields are left out: another
    print that is confirmed meanwhile is no reason to ask again."""
    relied_on = {
        "lines": [line.model_dump(mode="json", exclude={"before_g"}) for line in lines],
        "end": end_view(attempt).model_dump(mode="json"),
        "started_at": None if attempt.started_at is None else attempt.started_at.isoformat(),
        "questions": [str(other) for other in same_print.merge_candidates(session, attempt)],
        "result": attempt.owner_result,
        "waiting": attempt.waiting_result,
        "usage": attempt.usage_lines,
        "contents": [
            [str(row.revision_id), row.copies, row.good, row.failed, row.fit]
            for row in contents_of(session, attempt.id)
        ],
    }

    return sha256(dumps(relied_on, sort_keys=True).encode()).hexdigest()[:32]


def _what_was_said(attempt: Attempt) -> Said:
    if is_by_hand(attempt):
        return Said.BY_HAND

    return _SAID.get(AttemptState(attempt.state), Said.ENDED_UNSEEN)


def end_view(attempt: Attempt) -> EndView:
    """A print logged without an end only has the moment of logging, which isn't its end."""
    if is_by_hand(attempt) and attempt.ended_after is None:
        return EndView(ended_by=None, earliest_at=None, is_seen=False)

    return EndView(
        ended_by=attempt.ended_by,
        earliest_at=attempt.ended_after,
        is_seen=attempt.ended_by is not None and attempt.ended_after == attempt.ended_by,
    )


def _parts(session: Session, attempt: Attempt) -> list[PartLine]:
    rows = contents_of(session, attempt.id)
    refs = library.revision_refs(session, [row.revision_id for row in rows]) if rows else {}
    # One part and one piece: always. More: only while plates of the plan wait for the fit.
    asks_fit = attempt.contents_known and (
        (len(rows) == 1 and rows[0].copies == 1)
        or (
            attempt.planned_run_id is not None
            and bool(plan().waiting_for_fit(session, attempt.planned_run_id))
        )
    )
    parts = []

    for row in rows:
        ref = refs.get(row.revision_id)
        parts.append(
            PartLine(
                revision_id=row.revision_id,
                model_name=ref.model_name if ref else row.model_name,
                part_name=ref.part_name if ref else row.part_name,
                revision_label=ref.revision_label if ref else row.revision_label,
                copies=row.copies,
                good=row.good,
                failed=row.failed,
                fit=None if row.fit is None else FitResult(row.fit),
                asks_fit=asks_fit,
            )
        )

    return parts


def _saved(form: WaitingForm | None) -> SavedResult | None:
    if form is None:
        return None

    return SavedResult(
        result=form.result,
        parts=[
            SavedPart(revision_id=one.revision_id, good=one.good, failed=one.failed, fit=one.fit)
            for one in form.contents
        ],
        lines=[UsageLineView.model_validate(line) for line in as_stored(form.lines or ())],
        saved_at=form.saved_at,
        before_the_end=form.before_the_end,
    )


def same_print_question(session: Session, attempt: Attempt) -> SamePrintQuestion | None:
    others = same_print.open_questions(session, attempt)

    if not others:
        return None

    other = others[0]
    observed = [one for one in (attempt, other) if not is_by_hand(one)]
    # The printer's reports decide, also when the logged record says "Still printing".
    ends = {end_of(session, one) for one in observed}
    runs = next((end for end in (PrintEnd.RUNNING, PrintEnd.NOT_KNOWN) if end in ends), None)

    return SamePrintQuestion(
        kind=SamePrintKind.BY_HAND if len(observed) == 1 else SamePrintKind.POSSIBLY_THE_SAME,
        other_attempt_id=other.id,
        other_name=other.label,
        other_started_at=other.started_at,
        other_ended_by=end_view(other).ended_by,
        other_is_counted=is_counted(other),
        runs=runs or PrintEnd.ENDED,
    )

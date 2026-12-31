"""What the owner said about a print, read from its rows, and what a change made of it.

The words are in ``history_results``. This is for what an entry stores beside its sentence.
"""

from collections.abc import Mapping
from typing import Any

from sqlalchemy.orm import Session

from filamentry.activity.sentences import change
from filamentry.library import service as library
from filamentry.library.contracts import FitResult
from filamentry.printer.contents import contents_of
from filamentry.printer.history_results import Answers, PartAnswer
from filamentry.printer.history_subject import part_item
from filamentry.printer.models import Attempt
from filamentry.printer.results import outcome_of


def answers_of(session: Session, attempt: Attempt) -> Answers:
    """Everything the owner said about a print except its usage, to see and record changes."""
    rows = contents_of(session, attempt.id)
    refs = library.revision_refs(session, [row.revision_id for row in rows])

    return Answers(
        state=outcome_of(attempt),
        notes=attempt.notes,
        label=attempt.label,
        elapsed_s=attempt.elapsed_s,
        contents_known=attempt.contents_known,
        parts={
            row.revision_id: PartAnswer(
                part=part_item(refs[row.revision_id]) if row.revision_id in refs else None,
                copies=row.copies,
                good=row.good,
                failed=row.failed,
                fit=FitResult(row.fit or FitResult.UNTESTED),
            )
            for row in rows
        },
    )


def answer_changes(before: Answers, after: Answers) -> dict[str, Any]:
    """Old and new per field, only those that differ."""
    changes = {}

    if before.state != after.state:
        changes["state"] = change(before.state.value, after.state.value)

    if before.label != after.label:
        changes["name"] = change(before.label, after.label)
    if before.notes != after.notes:
        changes["notes"] = change(before.notes, after.notes)

    if before.elapsed_s != after.elapsed_s:
        changes["elapsed_s"] = change(before.elapsed_s, after.elapsed_s, "s")

    return {**changes, **contents_changes(before, after)}


def contents_changes(before: Answers, after: Answers) -> dict[str, Any]:
    """The plate with its counts: other contents drop counts, and an undo needs them back."""
    changes = {}

    if before.parts != after.parts:
        changes["contents"] = change(_stored_parts(before), _stored_parts(after))

    if before.contents_known != after.contents_known:
        changes["contents_known"] = change(before.contents_known, after.contents_known)

    return changes


def _stored_parts(answers: Answers) -> Mapping[str, Any]:
    return {
        str(revision_id): {
            "copies": part.copies,
            "good": part.good,
            "failed": part.failed,
            "fit": part.fit.value,
        }
        for revision_id, part in answers.parts.items()
    }

"""What the history says about the owner's answers: how a print turned out, its pieces and its note.

With new grams the ledger writes the entry and gets the words from here; else this module does.
"""

from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from filamentry.activity.contracts import NO_UNDO, Actor
from filamentry.activity.sentences import change
from filamentry.library import service as library
from filamentry.library.contracts import FitResult
from filamentry.printer import history, history_text
from filamentry.printer.contents import contents_of
from filamentry.printer.contracts import AttemptState
from filamentry.printer.history import About
from filamentry.printer.history_reservations import Reservations
from filamentry.printer.history_results import Answers, PartAnswer, marked_pieces
from filamentry.printer.history_subject import PrintSubject, part_item, subject_of
from filamentry.printer.models import Attempt
from filamentry.spools.contracts import PrintChanges


def answers_of(session: Session, attempt: Attempt) -> Answers:
    """Everything the owner said about a print except its usage, to see and record changes."""
    rows = contents_of(session, attempt.id)
    refs = library.revision_refs(session, [row.revision_id for row in rows])

    return Answers(
        state=AttemptState(attempt.state),
        notes=attempt.notes,
        elapsed_s=attempt.elapsed_s,
        parts={
            row.revision_id: PartAnswer(
                part=part_item(refs[row.revision_id]) if row.revision_id in refs else None,
                good=row.good,
                failed=row.failed,
                fit=FitResult(row.fit or FitResult.UNTESTED),
            )
            for row in rows
        },
    )


def _changes(before: Answers, after: Answers) -> dict[str, Any]:
    """Old and new per field, only those that differ."""
    changes = {}

    if before.state != after.state:
        changes["state"] = change(before.state.value, after.state.value)

    if before.notes != after.notes:
        changes["notes"] = change(before.notes, after.notes)

    if before.elapsed_s != after.elapsed_s:
        changes["elapsed_s"] = change(before.elapsed_s, after.elapsed_s, "s")

    if before.parts != after.parts:
        changes["contents"] = change(_counts(before), _counts(after))

    return changes


def _counts(answers: Answers) -> dict[str, Any]:
    return {
        str(revision_id): {"good": part.good, "failed": part.failed, "fit": part.fit.value}
        for revision_id, part in answers.parts.items()
    }


def words_for_ledger(
    actor: Actor, attempt: Attempt, subject: PrintSubject, before: Answers, after: Answers
) -> PrintChanges:
    """What the ledger's entry says about the print, beside what it used."""
    words = history_text.confirmed_with_grams(
        actor, subject, before, after, is_correction=attempt.usage_confirmed
    )

    return PrintChanges(
        called=words.called,
        result=words.result,
        changes=_changes(before, after),
        facts={history.RESULT_FACT: after.state.value},
        items=history.items_of(actor, About(subject), words.own),
    )


@dataclass(frozen=True)
class Confirmed:
    """What one form changed, for the entry about it when the usage stayed the same."""

    before: Answers
    after: Answers
    says_how_it_went: bool
    ends_undo: dict[str, str]


def record_confirmed(
    session: Session, actor: Actor, attempt: Attempt, confirmed: Confirmed
) -> None:
    before, after = confirmed.before, confirmed.after
    changes = _changes(before, after)
    subject = subject_of(session, attempt)
    earlier = history.last_result(session, attempt.id)
    marked = marked_pieces(before, after)
    only_note = changes.keys() == {"notes"} and not confirmed.says_how_it_went
    about = About(subject, history.used_spools(session, attempt))
    facts = {history.RESULT_FACT: after.state.value}
    corrects = None
    undo = NO_UNDO

    if only_note or (changes.keys() == {"notes"} and earlier is not None):
        words = history_text.note_changed(actor, subject, before, after)
        undo = history.while_unchanged(history.note(attempt.id))
        facts = {}
    elif earlier is None:
        kept = Reservations()

        if not attempt.usage_confirmed:
            kept = Reservations(kept=history.reserved_for(session, attempt.planned_run_id))

        words = history_text.result_saved(
            actor, subject, after, kept, has_grams=attempt.usage_confirmed
        )
        about = About(subject, (*kept.spools, *about.spools), history.planned_run(session, attempt))
    elif marked is not None:
        words = history_text.pieces_marked(actor, marked)
        undo = history.while_unchanged(history.pieces(attempt.id))
        facts = {}
    else:
        words = history_text.result_corrected(actor, subject, before, after)
        corrects = earlier

    history.log(
        session,
        actor,
        "attempt.updated",
        attempt,
        about,
        words,
        changes=changes,
        facts=facts,
        undo=undo,
        ends_undo={**_ended_values(attempt, changes), **confirmed.ends_undo},
        corrects=corrects,
    )


def _ended_values(attempt: Attempt, changes: dict[str, Any]) -> dict[str, str]:
    values = {"state": history.outcome, "notes": history.note, "contents": history.pieces}

    return history.changed(
        *(name(attempt.id) for field, name in values.items() if field in changes)
    )

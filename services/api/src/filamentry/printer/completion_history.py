"""What the history says about the owner's answers: how a print turned out, its pieces and its note.

With new grams the ledger writes the entry and gets the words from here; else this module does.
"""

from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from filamentry.activity.contracts import NO_UNDO, Actor
from filamentry.printer import history, history_text
from filamentry.printer.answers import answer_changes
from filamentry.printer.history import About
from filamentry.printer.history_reservations import Reservations
from filamentry.printer.history_results import Answers, marked_pieces
from filamentry.printer.history_subject import PrintSubject, subject_of
from filamentry.printer.models import Attempt
from filamentry.spools.contracts import PrintChanges


def words_for_ledger(
    actor: Actor,
    attempt: Attempt,
    subject: PrintSubject,
    before: Answers,
    after: Answers,
    ends_undo: dict[str, str],
) -> PrintChanges:
    """What the ledger's entry says about the print, beside what it used.

    ``ends_undo``: of the alerts and the fits that this form changes.
    """
    changes = answer_changes(before, after)
    words = history_text.confirmed_with_grams(
        actor, subject, before, after, is_correction=attempt.usage_confirmed
    )

    return PrintChanges(
        called=words.called,
        result=words.result,
        changes=changes,
        facts={history.RESULT_FACT: after.state.value},
        items=history.items_of(actor, About(subject), words.own),
        ends_undo={
            **history.uses(subject),
            **_ended_values(attempt, changes),
            **ends_undo,
        },
    )


@dataclass(frozen=True)
class Confirmed:
    """What one form changed, for an entry that the ledger doesn't write.

    ``ends_undo``: of the alerts and the fits.
    """

    before: Answers
    after: Answers
    says_how_it_went: bool
    ends_undo: dict[str, str]


def record_confirmed(
    session: Session, actor: Actor, attempt: Attempt, confirmed: Confirmed
) -> None:
    before, after = confirmed.before, confirmed.after
    changes = answer_changes(before, after)
    subject = subject_of(session, attempt)
    earlier = history.last_result(session, attempt.id)
    marked = marked_pieces(before, after)
    about = About(subject, history.used_spools(session, attempt))
    is_first_result = confirmed.says_how_it_went and earlier is None
    # A duration or a note says nothing about how it went, so the result is still to come.
    facts = {history.RESULT_FACT: after.state.value} if confirmed.says_how_it_went else {}
    corrects = None
    undo = NO_UNDO

    if changes.keys() == {"notes"} and not is_first_result:
        words = history_text.note_changed(actor, subject, before, after)
        undo = history.while_unchanged(history.note(attempt.id))
        facts = {}
    elif is_first_result:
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
        # Also for a duration before there is a result, which has no row of its own in D9.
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
        ends_undo=ended_by(attempt, confirmed),
        corrects=corrects,
    )


def ended_by(attempt: Attempt, confirmed: Confirmed) -> dict[str, str]:
    """The values of the print, its alerts and its fits that got a new value."""
    changes = answer_changes(confirmed.before, confirmed.after)

    return {**_ended_values(attempt, changes), **confirmed.ends_undo}


def _ended_values(attempt: Attempt, changes: dict[str, Any]) -> dict[str, str]:
    values = {"state": history.outcome, "notes": history.note, "contents": history.pieces}

    return history.changed(
        *(name(attempt.id) for field, name in values.items() if field in changes)
    )

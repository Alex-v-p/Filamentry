"""What the owner does with prints, each as one act that can be undone right after.

Every act locks its prints in ID order, checks the versions it was given, and keeps a step for
``undoing``.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.activity.kept_values import KeptValue, record_kept_values
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError
from filamentry.printer import (
    attempts,
    completion,
    filament_use,
    history,
    history_record_text,
    matching,
    proposals,
    releasing,
    same_print,
)
from filamentry.printer.attempts import NewAttempt, for_edit, get_attempt
from filamentry.printer.history import About
from filamentry.printer.history_subject import print_item, subject_of
from filamentry.printer.models import Attempt
from filamentry.printer.results import outcome_of
from filamentry.printer.saved_form import Confirmation, submitted
from filamentry.printer.undo_steps import Act, UndoKind, keep_step, undoable
from filamentry.spools import service as spools
from filamentry.spools.contracts import SETTLEMENT_NUMBER_FACT


@dataclass(frozen=True)
class Done:
    """``undo_id`` None: nothing changed, so there is nothing to undo."""

    attempt: Attempt
    undo_id: UUID | None


def log(session: Session, actor: Actor, new: NewAttempt, request_key: str) -> Done:
    """Undoing it hides the print again, as if it was never logged."""
    attempt = attempts.log(session, actor, new, request_key)
    act = Act(UndoKind.LOGGED, event_id=_newest_entry_id(session, attempt))
    keep_step(session, act, [attempt])

    return Done(attempt, act.undo_id)


def save_result(
    session: Session,
    actor: Actor,
    attempt_id: UUID,
    version: int,
    form: Confirmation,
    request_key: str,
) -> Done:
    attempt = for_edit(session, attempt_id, version)

    with undoable(session, UndoKind.CONFIRMED, [attempt]) as act:
        with submitted(attempt, form) as answer:
            if not proposals.keep_if_disputed(session, actor, attempt, answer):
                completion.confirm(session, actor, attempt, answer, request_key)
        act.event_id = _newest_entry_id(session, attempt)

    return Done(attempt, act.undo_id)


def _newest_entry_id(session: Session, attempt: Attempt) -> UUID | None:
    newest = history.newest_entry(session, attempt.id)

    return None if newest is None else newest.id


def note_kept_values(
    session: Session, actor: Actor, attempt_id: UUID, values: Sequence[KeptValue]
) -> None:
    """The entry about what the owner didn't keep, beside that of the save."""
    attempt = get_attempt(session, attempt_id)
    record_kept_values(session, actor, "attempt.values_kept", print_item(attempt), values)


def link(
    session: Session,
    actor: Actor,
    attempt_id: UUID,
    version: int,
    *,
    plate_id: UUID | None,
    planned_run_id: UUID | None,
) -> Done:
    """``plate_id`` None: it isn't in the library. ``planned_run_id`` None: the owner named only
    the plate, and the plan says which planned print that is."""
    attempt = for_edit(session, attempt_id, version)
    # Choosing the same plate again must not move the print on to the next copy in the plan.
    is_kept = attempt.planned_run_id is not None and attempt.plate_id == plate_id

    if planned_run_id is None and not is_kept:
        planned_run_id = matching.planned_run_for(session, attempt, plate_id)

    with undoable(session, UndoKind.LINKED, [attempt]) as act:
        act.event_id = matching.apply_match(
            session,
            actor,
            attempt,
            plate_id=plate_id,
            method=matching.NOT_IN_LIBRARY if plate_id is None else matching.BY_OWNER,
            planned_run_id=planned_run_id,
        )

    return Done(attempt, act.undo_id)


def unlink(session: Session, actor: Actor, attempt_id: UUID, version: int) -> Done:
    attempt = for_edit(session, attempt_id, version)

    with undoable(session, UndoKind.LINKED, [attempt]) as act:
        act.event_id = matching.undo_match(session, actor, attempt)

    return Done(attempt, act.undo_id)


def fold_form(session: Session, attempt_id: UUID, *, is_folded: bool) -> None:
    """ "Later", on every device. Not a change of the print, so its version stays."""
    attempt = get_attempt(session, attempt_id, lock=True)

    if (attempt.form_folded_at is not None) != is_folded:
        # Through the table, because the ORM would give the print a new version.
        table = Attempt.metadata.tables[Attempt.__tablename__]
        session.execute(
            table.update()
            .where(table.c.id == attempt_id)
            .values(form_folded_at=utc_now() if is_folded else None)
        )
        session.expire(attempt)


# --- "They're two prints" -------------------------------------------------------------------------


def keep_apart(
    session: Session,
    actor: Actor,
    attempt_id: UUID,
    version: int,
    other_id: UUID,
    request_key: str,
) -> Done:
    """Never asked again. A result that waited for this answer is booked now, by the usual rules."""
    prints = {
        print_id: get_attempt(session, print_id, lock=True)
        for print_id in sorted({attempt_id, other_id})
    }
    attempt = for_edit(session, attempt_id, version)
    other = prints[other_id]

    if other not in same_print.open_questions(session, attempt):
        raise ConflictError("This question isn't open any more.", code="question_not_open")

    filament_use.lock_spools(session, attempt.planned_run_id, other.planned_run_id)

    with undoable(session, UndoKind.KEPT_APART, list(prints.values())) as act:
        act.extra = {"pair": sorted((str(attempt_id), str(other_id)))}
        same_print.keep_apart(session, attempt_id, other_id)
        released = [
            one
            for one in prints.values()
            if releasing.release(session, actor, one, f"apart:{request_key}") is not None
        ]

        for one in prints.values():
            filament_use.report(session, one)

        act.event_id = _record_kept_apart(session, actor, attempt, other, released)

    return Done(attempt, act.undo_id)


def _record_kept_apart(
    session: Session, actor: Actor, attempt: Attempt, other: Attempt, released: Sequence[Attempt]
) -> UUID:
    first, second = subject_of(session, attempt), subject_of(session, other)
    booked = [line for one in released for line in history.used(session, one)]
    words = history_record_text.prints_kept_apart(
        actor, first, second, history_record_text.used_line(booked)
    )
    used_spools = tuple(item for one in released for item in history.used_spools(session, one))
    facts = {}
    ends_undo: dict[str, str] = {}

    for one in released:
        # The entry is about both prints, so what is the result of one stands under its ID.
        facts[str(one.id)] = {
            history.RESULT_FACT: outcome_of(one).value,
            SETTLEMENT_NUMBER_FACT: one.settlement_number,
        }
        ends_undo |= history.changed(
            spools.usage_value(one.id), history.outcome(one.id), history.pieces(one.id)
        )

    return history.log(
        session,
        actor,
        "attempt.kept_apart",
        attempt,
        About(first, used_spools, (print_item(other), *second.items)),
        words,
        facts=facts,
        undo=history.while_unchanged(history.outcome(attempt.id), history.outcome(other.id)),
        ends_undo=ends_undo,
    )

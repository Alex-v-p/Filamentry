"""Accepting the estimates of many prints at once."""

from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.core.errors import DomainError
from filamentry.printer import facts, filament_use, history
from filamentry.printer.completion import confirm, to_confirm
from filamentry.printer.completion_history import Confirmed
from filamentry.printer.estimates_history import AcceptedEstimate, record_accepted
from filamentry.printer.form_facts import basis_of
from filamentry.printer.form_lines import SuggestedLine as SuggestedLine
from filamentry.printer.form_lines import draft_lines
from filamentry.printer.form_lines import suggestion as suggestion
from filamentry.printer.history_reservations import ReservedFilament
from filamentry.printer.models import Attempt
from filamentry.printer.to_confirm import (
    StillThere,
    accepted_form,
    oldest_end_first,
    why_it_needs_a_number,
)
from filamentry.printer.undo_steps import Act, UndoKind, keep_step, snapshot


@dataclass(frozen=True)
class Wish:
    """One print of the list, as the owner saw it."""

    attempt_id: UUID
    version: int
    basis: str


@dataclass(frozen=True)
class Accepted:
    accepted: list[UUID]
    # With the reason why the print still needs a number, or "changed_elsewhere".
    skipped: list[tuple[UUID, str]]
    undo_id: UUID | None = None


def accept_estimates(
    session: Session, actor: Actor, wishes: Sequence[Wish], request_key: str
) -> Accepted:
    """Confirms exactly the estimates that the owner saw, each print on its own.

    One that changed since, or that needs an answer now, stays on the list with its reason. This is
    one act of the owner, so all prints that were saved share one entry and one undo.
    """
    seen = {wish.attempt_id: wish for wish in wishes}
    # Prints, then spools, then models, each in ID order: see ``completion.confirm``.
    attempts = session.scalars(
        select(Attempt)
        .where(Attempt.id.in_(seen))
        .order_by(Attempt.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()
    filament_use.lock_spools(session, *(attempt.planned_run_id for attempt in attempts))
    facts.lock_models(session, attempts)

    waiting = set(session.scalars(to_confirm().with_only_columns(Attempt.id)))
    skipped = [(attempt_id, "not_found") for attempt_id in seen.keys() - {a.id for a in attempts}]
    accepted: list[AcceptedEstimate] = []
    act = Act(UndoKind.ACCEPTED)

    for attempt in sorted(attempts, key=oldest_end_first):
        before = snapshot(session, attempt)
        reserved = history.reserved_for(session, attempt.planned_run_id)
        outcome = _accept(
            session, actor, attempt, seen[attempt.id], request_key, is_waiting=attempt.id in waiting
        )

        if isinstance(outcome, str):
            skipped.append((attempt.id, outcome))
            continue

        unused = _no_longer_reserved(session, attempt, reserved)
        accepted.append(AcceptedEstimate(attempt, outcome, unused))
        act.before.append(before)

    if accepted:
        act.event_id = record_accepted(session, actor, accepted)
        keep_step(session, act, [one.attempt for one in accepted])

    return Accepted([one.attempt.id for one in accepted], skipped, act.undo_id)


def _accept(
    session: Session,
    actor: Actor,
    attempt: Attempt,
    wish: Wish,
    request_key: str,
    *,
    is_waiting: bool,
) -> Confirmed | str:
    """The reason when it isn't saved. Every condition is judged again, as it is now."""
    if not is_waiting:
        return "already_confirmed"

    lines = draft_lines(session, attempt)
    # What the prints before it took is off the spools by now.
    reason = why_it_needs_a_number(session, attempt, lines, StillThere(session))

    if reason is not None:
        return reason

    if attempt.version != wish.version or basis_of(session, attempt) != wish.basis:
        return "changed_elsewhere"

    try:
        # One print that is refused must not undo the others.
        with session.begin_nested():
            return confirm(
                session,
                actor,
                attempt,
                accepted_form(session, attempt, lines),
                request_key,
                record_event=False,
            )
    except DomainError as error:
        return error.code


def _no_longer_reserved(
    session: Session, attempt: Attempt, before: Sequence[ReservedFilament]
) -> list[ReservedFilament]:
    """What became free on spools that the print didn't use."""
    used = {spool.id for spool in history.used_spools(session, attempt)}
    still_reserved = {one.spool.id for one in history.reserved_for(session, attempt.planned_run_id)}

    return [one for one in before if one.spool.id not in used | still_reserved]

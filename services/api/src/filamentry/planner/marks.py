"""What the owner says about prints and visits. Nothing here reaches a printer."""

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.planner.not_built import not_built
from filamentry.planner.plan_contracts import MissedVisitAnswer
from filamentry.planner.schemas_follow import MarkedView, StartFactsView, StartSpool


def start_facts(session: Session, run_id: UUID) -> StartFactsView:
    not_built()


def mark_started(
    session: Session,
    actor: Actor,
    run_id: UUID,
    *,
    started_at: datetime,
    spools: Sequence[StartSpool],
) -> MarkedView:
    """Writes down a print the owner started. Its estimate is held on the spool it really uses, and
    the plate's own reservation stays until the print is confirmed."""
    not_built()


def link_print(session: Session, actor: Actor, attempt_id: UUID, run_id: UUID) -> UUID:
    """ "It's one of my plates". Returns the entry in the history, for Undo."""
    not_built()


def leave_outside(session: Session, actor: Actor, attempt_id: UUID) -> UUID | None:
    """ "Leave it out of the plan". None: that was said already."""
    not_built()


def say_when_it_ends(
    session: Session, actor: Actor, attempt_id: UUID, ends_at: datetime | None
) -> UUID | None:
    not_built()


def answer_missed_visit(
    session: Session, actor: Actor, run_id: UUID, planned_at: datetime, answer: MissedVisitAnswer
) -> None:
    """Once per plate and visit, the same on every device."""
    not_built()


def keep_out(session: Session, actor: Actor, run_id: UUID) -> UUID | None:
    """ "Keep it left out": left out by the owner from now on. It isn't part of the draft."""
    not_built()


def keep_risk(session: Session, actor: Actor, run_id: UUID) -> UUID | None:
    """ "Keep the plan", although no spool can hold a second try."""
    not_built()

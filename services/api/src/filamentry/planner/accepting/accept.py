"""Accepting a plan: everything in one step, or nothing at all.

The order of the steps and of the locks is in docs/architecture/README.md, "Plans".
"""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.planner.not_built import not_built
from filamentry.planner.plan_contracts import AcceptedPlan, PrintedBefore
from filamentry.planner.schemas_builds import FitAnswers


def accept(
    session: Session,
    actor: Actor,
    plan_id: UUID,
    *,
    seen_basis: str,
    printed_before: Sequence[PrintedBefore] = (),
) -> AcceptedPlan:
    """Stores the draft in the projects, reserves the filament and gives the plan its number.

    Accepting it again changes nothing. A ConflictError has a code of ``PlanRefusal``.
    """
    not_built()


def accept_change(
    session: Session, actor: Actor, offer: str, *, fit: FitAnswers | None = None
) -> AcceptedPlan:
    """The plan that a preview showed, made and accepted in one step. ``plan_changed`` when
    anything differs from what the preview was made from."""
    not_built()

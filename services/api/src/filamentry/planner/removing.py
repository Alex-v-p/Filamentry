"""Removing the accepted plan, and taking prints out of it."""

from collections.abc import Collection
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.planner.not_built import not_built
from filamentry.planner.schemas_accept import PlanRemovedView, RemovePlanPreview


def preview_removal(session: Session) -> RemovePlanPreview:
    not_built()


def remove_plan(session: Session, actor: Actor, plan_id: UUID) -> PlanRemovedView:
    """Frees the prints that haven't started. The projects stay open, and not planned."""
    not_built()


def take_out_of_plan(session: Session, actor: Actor, run_ids: Collection[UUID]) -> None:
    """For a project that is stopped (``stopping.py``): its prints leave the accepted plan and what
    hasn't started is freed. A plan with nothing left in it is finished."""
    not_built()

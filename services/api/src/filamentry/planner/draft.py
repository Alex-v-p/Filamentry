"""The one draft: what the owner changed since the accepted plan."""

from collections.abc import Sequence
from typing import Any

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.planner.not_built import not_built
from filamentry.planner.schemas_builds import DraftDiscarded, DraftView
from filamentry.planner.schemas_draft import DraftChange


def read_draft(session: Session) -> DraftView:
    not_built()


def change_draft(session: Session, changes: Sequence[DraftChange]) -> DraftView:
    """Per field the last change counts. One about a plate that started meanwhile is dropped."""
    not_built()


def discard_draft(session: Session, actor: Actor) -> DraftDiscarded:
    not_built()


def used_changes(session: Session) -> dict[str, Any]:
    """The stored value per field, without those of stopped projects: what a plan is made with
    (``NewPlan.draft``)."""
    not_built()


def store_in_projects(session: Session, draft: dict[str, Any]) -> dict[str, Any]:
    """For accepting: writes these values into the projects and takes them out of the draft.
    Returns what was there before, for Undo. Requires ``lock_planner``.

    A pin has no place in a project: it stays in the plan (``NewPlan.draft``), and which project
    goes first in ``NewPlan.first_project_id``."""
    not_built()


def put_back(session: Session, before: dict[str, Any], draft: dict[str, Any]) -> None:
    """For undoing that. A field that changed since keeps the later change."""
    not_built()

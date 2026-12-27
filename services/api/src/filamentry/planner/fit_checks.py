"""Fit checks: what the owner says about test prints, and what that lets go."""

from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.planner.not_built import not_built
from filamentry.planner.schemas_builds import FitAnswers, FitSaved, FitView


def open_checks(session: Session, plate_id: UUID | None) -> FitView:
    """The check that this plate belongs to, else the oldest open one."""
    not_built()


def save_answers(session: Session, actor: Actor, answers: FitAnswers) -> FitSaved:
    """The answer also goes to the library, per part. It confirms no print."""
    not_built()

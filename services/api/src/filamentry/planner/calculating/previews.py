"""A plan with changes that aren't saved. It is never stored and replaces nothing."""

from sqlalchemy.orm import Session

from filamentry.planner.not_built import not_built
from filamentry.planner.schemas_calculate import PreviewChange, PreviewView


def preview(session: Session, change: PreviewChange) -> PreviewView:
    """Within 10 s, else ``took_too_long``."""
    not_built()

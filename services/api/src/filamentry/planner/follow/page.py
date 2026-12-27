"""The planner page."""

from sqlalchemy.orm import Session

from filamentry.planner.not_built import not_built
from filamentry.planner.schemas_follow import PageView


def read_page(session: Session) -> PageView:
    not_built()

"""The page "What to print": every open project as it is with the draft."""

from sqlalchemy.orm import Session

from filamentry.planner.not_built import not_built
from filamentry.planner.schemas_builds import EditView


def read_edit_page(session: Session) -> EditView:
    not_built()

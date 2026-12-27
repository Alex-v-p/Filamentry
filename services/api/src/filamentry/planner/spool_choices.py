"""The spools that one or more planned prints could use."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.planner.not_built import not_built
from filamentry.planner.schemas_calculate import SpoolChoicesView


def spool_choices(session: Session, run_ids: Sequence[UUID]) -> SpoolChoicesView:
    """Several prints need one colour, and a spool that holds them together."""
    not_built()

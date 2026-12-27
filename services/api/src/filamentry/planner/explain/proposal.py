"""A proposal as its page shows it."""

from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.planner.not_built import not_built
from filamentry.planner.schemas_calculate import ProposalView


def read_proposal(session: Session, plan_id: UUID) -> ProposalView:
    """Also one that was turned down or replaced. ``not_found`` when it never existed."""
    not_built()

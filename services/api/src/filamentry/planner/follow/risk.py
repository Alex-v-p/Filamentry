"""Before a plate that has no spool for a second try."""

from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.planner.not_built import not_built
from filamentry.planner.schemas_follow import RiskView


def read_risk(session: Session, plate_id: UUID | None) -> RiskView:
    not_built()

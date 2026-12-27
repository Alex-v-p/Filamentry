"""The table "Plates in order", with search, filter and order."""

from sqlalchemy.orm import Session

from filamentry.planner.not_built import not_built
from filamentry.planner.schemas_follow import PlateFilter, PlateSort, PlatesView


def list_plates(
    session: Session,
    *,
    search: str,
    chosen: PlateFilter,
    sort: PlateSort,
    limit: int,
    offset: int,
) -> PlatesView:
    not_built()

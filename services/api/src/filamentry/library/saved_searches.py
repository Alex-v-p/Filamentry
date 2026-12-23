"""Searches that the owner keeps under a name."""

from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.library.contracts import SavedChange
from filamentry.library.saved_filters import SavedFilters
from filamentry.library.schemas_names import SavedSearchOut


def list_saved_searches(session: Session) -> list[SavedSearchOut]:
    raise NotImplementedError


def create_saved_search(
    session: Session, actor: Actor, name: str, filters: SavedFilters
) -> SavedChange:
    raise NotImplementedError


def update_saved_search(
    session: Session,
    actor: Actor,
    search_id: UUID,
    name: str,
    filters: SavedFilters,
    *,
    version: int,
) -> SavedChange:
    raise NotImplementedError


def delete_saved_search(session: Session, actor: Actor, search_id: UUID) -> SavedChange:
    raise NotImplementedError

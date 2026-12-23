"""The library calls this module needs that are not all part of the library's contract yet."""

from collections.abc import Iterator
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.core.errors import ServiceUnavailableError
from filamentry.library import service as library
from filamentry.library.contracts import LibraryQuery, SearchHit

PAGE_SIZE = 200


def all_models(session: Session, query: LibraryQuery | None = None) -> Iterator[SearchHit]:
    offset = 0

    while True:
        hits, total = library.search(
            session, query or LibraryQuery(), limit=PAGE_SIZE, offset=offset
        )
        yield from hits
        offset += PAGE_SIZE

        if not hits or offset >= total:
            return


def set_description(session: Session, actor: Actor, model_id: UUID, description: str) -> None:
    """Writes an accepted description through the library.

    ASSUMPTION(library-description): the library offers
    ``set_description(session, actor, model_id, description)``. Until it does, accepting a
    description is refused and the suggestion stays.
    """
    write = getattr(library, "set_description", None)

    if write is None:
        raise ServiceUnavailableError(
            "Descriptions cannot be changed yet.", code="library_cannot_apply"
        )

    write(session, actor, model_id, description)

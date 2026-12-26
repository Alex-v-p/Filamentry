"""What this module reads from the library beyond single calls."""

from collections.abc import Iterator, Sequence
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.library import service as library
from filamentry.library.contracts import LibraryQuery, SearchHit
from filamentry.library.service import DecidedSuggestion, SuggestionOutcome

__all__ = [
    "DecidedSuggestion",
    "SuggestionOutcome",
    "all_models",
    "decided_tags",
    "open_tags",
]

PAGE_SIZE = 200


def all_models(session: Session, query: LibraryQuery | None = None) -> Iterator[SearchHit]:
    """The whole library, page by page."""
    offset = 0

    while True:
        hits, total = library.search(
            session, query or LibraryQuery(), limit=PAGE_SIZE, offset=offset
        )
        yield from hits
        offset += PAGE_SIZE

        if not hits or offset >= total:
            return


def open_tags(session: Session, model_id: UUID | None = None) -> list[UUID]:
    """The library's tag suggestions that wait for a decision."""
    return library.open_suggestions(session, model_id)


def decided_tags(session: Session, proposal_ids: Sequence[UUID]) -> dict[UUID, DecidedSuggestion]:
    """The tag suggestions that the owner already settled in the library, by typing, removing or
    deciding that tag there."""
    return library.decided_suggestions(session, proposal_ids)

"""Reading the whole library, page by page."""

from collections.abc import Iterator

from sqlalchemy.orm import Session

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

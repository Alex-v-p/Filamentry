"""Help while typing, and what to offer when nothing was found."""

from sqlalchemy.orm import Session

from filamentry.library.contracts import LibraryQuery, NearMisses, Suggestions


def suggest(session: Session, text: str) -> Suggestions:
    raise NotImplementedError


def near_misses(session: Session, query: LibraryQuery) -> NearMisses:
    raise NotImplementedError

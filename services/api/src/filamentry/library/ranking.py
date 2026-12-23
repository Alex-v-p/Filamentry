"""Which models a query shows, and in which order."""

from collections.abc import Collection
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.library.contracts import FilterChoices, LibraryCounts, LibraryQuery, Ranking


def ranked_models(
    session: Session, query: LibraryQuery, *, among: Collection[UUID] | None = None
) -> Ranking:
    raise NotImplementedError


def filter_choices(
    session: Session, query: LibraryQuery, *, among: Collection[UUID] | None = None
) -> FilterChoices:
    raise NotImplementedError


def library_counts(session: Session) -> LibraryCounts:
    raise NotImplementedError

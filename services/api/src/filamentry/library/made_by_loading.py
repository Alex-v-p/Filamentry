"""Which tag names and collections were made while the demo data loads.

Sample models and the owner's own can share these, so the rows carry no mark. The load runs next to
whatever the owner does meanwhile: only what the load itself inserted may count as made by it.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from uuid import UUID


@dataclass(frozen=True)
class MadeByLoading:
    tag_names: set[UUID] = field(default_factory=set)
    collections: set[UUID] = field(default_factory=set)


_made: ContextVar[MadeByLoading | None] = ContextVar("library_made_by_loading", default=None)


@contextmanager
def note_what_is_made() -> Iterator[MadeByLoading]:
    """For loading the demo data. Holds the IDs that were inserted in this block."""
    made = MadeByLoading()
    token = _made.set(made)

    try:
        yield made
    finally:
        _made.reset(token)


def note_tag_name(inserted_id: UUID | None) -> None:
    """None: the name was there already."""
    made = _made.get()

    if made is not None and inserted_id is not None:
        made.tag_names.add(inserted_id)


def note_collection(inserted_id: UUID | None) -> None:
    """None: the collection was there already."""
    made = _made.get()

    if made is not None and inserted_id is not None:
        made.collections.add(inserted_id)


def is_used_by_loading(collection_id: UUID) -> bool:
    """Whether a sample model is what gets into a collection of the owner now: he didn't use it."""
    made = _made.get()

    return made is not None and collection_id not in made.collections

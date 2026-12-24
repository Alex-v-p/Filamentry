"""Answering "what if": do the real thing, read the answer and leave nothing behind."""

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy.orm import Session


@contextmanager
def leaving_nothing(session: Session) -> Iterator[None]:
    """Takes back everything that is written inside, and the locks with it.

    A preview made this way can't say something else than the save, because it is the save.
    """
    savepoint = session.begin_nested()

    try:
        yield
    finally:
        savepoint.rollback()

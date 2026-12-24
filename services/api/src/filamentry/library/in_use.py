"""Announces which revision of a part is in use, after everything that can change it.

That follows from the owner's choice, the fits and the prints (``standings.py``), so many functions
can change it. Each of them is wrapped in ``announced``. Who listens isn't the library's business.
"""

from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from functools import wraps
from typing import Any, Concatenate
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.core.clock import utc_now
from filamentry.core.listeners import announce
from filamentry.library.contracts import FitNote, NewRevision, PrintFact, UnknownContentsPrint
from filamentry.library.models import Part, PrintRecord, Revision
from filamentry.library.standings import load_standings


@dataclass(frozen=True)
class RevisionInUse:
    """The revision of a part that is in use now. It can be the same as before: a listener
    compares it with what it holds."""

    part_id: UUID
    revision_id: UUID
    # All revisions of the part, because something can still hold another one.
    revision_ids: tuple[UUID, ...]
    at: datetime


_IS_ANNOUNCED = "library.in_use.is_announced"


def announced[**Rest, Result](
    models_of: Callable[..., Iterable[UUID]],
) -> Callable[
    [Callable[Concatenate[Session, Rest], Result]], Callable[Concatenate[Session, Rest], Result]
]:
    """``models_of`` gets the arguments of the function and names the models it can change.

    It runs before the function has its locks, so it may only read IDs and never load a row.
    """

    def decorate(
        function: Callable[Concatenate[Session, Rest], Result],
    ) -> Callable[Concatenate[Session, Rest], Result]:
        @wraps(function)
        def wrapper(session: Session, /, *args: Rest.args, **kwargs: Rest.kwargs) -> Result:
            # A wrapped function can call another one, and then the outer one announces.
            if session.info.get(_IS_ANNOUNCED):
                return function(session, *args, **kwargs)

            model_ids = set(models_of(session, *args, **kwargs))
            session.info[_IS_ANNOUNCED] = True

            try:
                result = function(session, *args, **kwargs)
            finally:
                session.info.pop(_IS_ANNOUNCED, None)

            _announce(session, sorted(model_ids))

            return result

        return wrapper

    return decorate


def _announce(session: Session, model_ids: Sequence[UUID]) -> None:
    session.flush()
    now = utc_now()
    standings = [one for found in load_standings(session, model_ids).values() for one in found]

    # In a fixed order, as everything that locks.
    for standing in sorted(standings, key=lambda one: one.part.id):
        if standing.best is not None:
            revision_ids = tuple(item.revision.id for item in standing.revisions)
            announce(
                session,
                RevisionInUse(standing.part.id, standing.best.revision.id, revision_ids, now),
            )


# --- Which models a function is about -------------------------------------------------------------


def of_part(session: Session, _actor: Any, part_id: UUID, *_: Any, **__: Any) -> list[UUID]:
    return list(session.scalars(select(Part.model_id).where(Part.id == part_id)))


def of_new_revision(session: Session, actor: Any, new: NewRevision) -> list[UUID]:
    return of_part(session, actor, new.part_id)


def of_revision(session: Session, _actor: Any, revision_id: UUID, *_: Any, **__: Any) -> list[UUID]:
    return _of_revisions(session, [revision_id])


def of_fit(session: Session, _actor: Any, note: FitNote, **_: Any) -> list[UUID]:
    return _of_revisions(session, [note.revision_id])


def of_prints(
    session: Session,
    attempt_id: UUID,
    facts: Sequence[PrintFact],
    *,
    unknown_contents: Sequence[UnknownContentsPrint] = (),
) -> list[UUID]:
    """Also the models that an earlier report of this attempt was about."""
    known = session.scalars(
        select(PrintRecord.model_id).where(PrintRecord.attempt_id == attempt_id).distinct()
    )

    return [
        *known,
        *_of_revisions(session, [fact.revision_id for fact in facts]),
        *[unknown.model_id for unknown in unknown_contents],
    ]


def of_imported_print(session: Session, imported: Any) -> list[UUID]:
    return _of_revisions(session, [imported.revision_id])


def _of_revisions(session: Session, revision_ids: Collection[UUID]) -> list[UUID]:
    statement = (
        select(Part.model_id)
        .join(Revision, Revision.part_id == Part.id)
        .where(Revision.id.in_(revision_ids))
        .distinct()
    )

    return list(session.scalars(statement))

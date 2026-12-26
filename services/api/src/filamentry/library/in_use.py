"""Which revision of a part is in use: it never changes by itself, and other modules hear about it.

It follows from the stored choice, the fits and the prints (``standings.py``), so many functions
can change it. Inside such a function ``keep_in_use`` surrounds the change itself: when that would
bring another revision into use, the present one is stored as the choice (D2, "Revision in use").
Around the function ``announced`` then tells which one is in use. Who listens isn't the library's
business.
"""

from collections.abc import Callable, Collection, Iterable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from functools import wraps
from typing import Any, Concatenate
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from filamentry.core.clock import utc_now
from filamentry.core.listeners import announce
from filamentry.library.contracts import (
    FitNote,
    FitResult,
    NewRevision,
    PrintFact,
    UnknownContentsPrint,
)
from filamentry.library.models import FitRecord, Part, PrintRecord, Revision
from filamentry.library.standings import PartStanding, load_standings
from filamentry.library.undo_values import part_value

# --- Keeping it ---------------------------------------------------------------------------------


@dataclass
class KeptChoice:
    """What ``keep_in_use`` did, for the entry in the history of the same save."""

    # Names for ``changed_values``: the choice of these parts was stored now.
    changed_values: list[str] = field(default_factory=list)
    # The revision that was in use, by part. A part without a revision is left out.
    in_use: dict[UUID, UUID] = field(default_factory=dict)
    _let_go: set[UUID] = field(default_factory=set)

    def let_go(self, part_id: UUID) -> None:
        """The change is meant to bring another revision into use."""
        self._let_go.add(part_id)

    def is_let_go(self, part_id: UUID) -> bool:
        return part_id in self._let_go


@contextmanager
def keep_in_use(session: Session, *part_ids: UUID) -> Iterator[KeptChoice]:
    """The revisions in use of these parts stay in use, whatever changes in this block.

    The caller has locked their models. Write the history after the block: undoing the entry then
    also takes back the choice that was stored here. A revision that is deleted isn't kept.
    """
    session.flush()
    _read_again(session, part_ids)
    before = standings_of(session, part_ids)
    results_before = {part_id: _results(one) for part_id, one in before.items()}
    kept = KeptChoice(
        in_use={part_id: one.best.revision.id for part_id, one in before.items() if one.best}
    )

    yield kept

    session.flush()

    for part_id, now in standings_of(session, sorted(kept.in_use)).items():
        revision_id = kept.in_use[part_id]
        is_there = any(one.revision.id == revision_id for one in now.live_revisions)

        if kept.is_let_go(part_id) or not is_there or _by_rule(now) == revision_id:
            continue

        # A choice that the app stored earlier is stored again when this change needs it too. The
        # earlier change can't be undone alone then: that would bring another revision into use.
        is_needed_anew = (
            now.chosen is not None
            and now.chosen.revision.id == revision_id
            and now.chosen.revision.kept_by_app
            and _favours_another(revision_id, results_before[part_id], _results(now))
        )

        if now.chosen is None or is_needed_anew:
            _store_choice(session, revision_id)
            kept.changed_values.append(part_value(part_id, "preferred"))


def choose(session: Session, revision: Revision, kept: KeptChoice) -> None:
    """Stores the owner's choice as a part of another save, which has the entry."""
    clear_choice(session, revision.part_id)
    revision.preferred_at = utc_now()
    kept.changed_values.append(part_value(revision.part_id, "preferred"))


def clear_choice(session: Session, part_id: UUID) -> Revision | None:
    """Returns the revision that was chosen. At most one can be, so clear it before the next."""
    chosen = session.scalar(
        select(Revision).where(Revision.part_id == part_id, Revision.preferred_at.is_not(None))
    )

    if chosen is not None:
        chosen.preferred_at = None
        chosen.kept_by_app = False
        session.flush()

    return chosen


def standings_of(session: Session, part_ids: Collection[UUID]) -> dict[UUID, PartStanding]:
    """Also of removed parts: what is in use there has to be the same when they come back."""
    model_ids = session.scalars(select(Part.model_id).where(Part.id.in_(part_ids)).distinct()).all()
    by_model = load_standings(session, model_ids, with_removed_parts=True)
    found = {one.part.id: one for parts in by_model.values() for one in parts}

    return {part_id: found[part_id] for part_id in part_ids if part_id in found}


def _by_rule(standing: PartStanding) -> UUID | None:
    return standing.by_rule.revision.id if standing.by_rule else None


type _Results = dict[UUID, tuple[bool, bool]]  # by revision: whether it fits, and has failed


def _results(standing: PartStanding) -> _Results:
    return {
        one.revision.id: (one.fit is FitResult.FIT_CONFIRMED, one.has_failed)
        for one in standing.live_revisions
    }


def _favours_another(revision_id: UUID, before: _Results, after: _Results) -> bool:
    """Whether this change is a reason for the rule to leave the revision that is in use."""
    fitted, had_failed = before[revision_id]
    fits, has_failed = after[revision_id]

    if (fitted and not fits) or (has_failed and not had_failed):
        return True

    # A new revision is as one that failed before: from now on the rule can choose it.
    return any(
        (fits and not before.get(other_id, (False, True))[0])
        or (not has_failed and before.get(other_id, (False, True))[1])
        for other_id, (fits, has_failed) in after.items()
        if other_id != revision_id
    )


def _read_again(session: Session, part_ids: Collection[UUID]) -> None:
    """Replaces what the session read of these parts before the model was locked."""
    revision_ids = select(Revision.id).where(Revision.part_id.in_(part_ids))

    for query in (
        select(Revision).where(Revision.part_id.in_(part_ids)),
        select(PrintRecord).where(PrintRecord.revision_id.in_(revision_ids)),
        select(FitRecord).where(FitRecord.revision_id.in_(revision_ids)),
    ):
        session.scalars(query.execution_options(populate_existing=True)).all()


def _store_choice(session: Session, revision_id: UUID) -> None:
    """Quietly: an open form about this revision stays valid."""
    session.execute(
        update(Revision)
        .where(Revision.id == revision_id)
        .values(preferred_at=utc_now(), kept_by_app=True, updated_at=Revision.updated_at)
        .execution_options(synchronize_session=False)
    )
    session.expire(session.get_one(Revision, revision_id))


# --- Announcing it ------------------------------------------------------------------------------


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


def of_fits_of_print(session: Session, attempt_id: UUID, *_: Any, **__: Any) -> list[UUID]:
    given = select(FitRecord.revision_id).where(FitRecord.attempt_id == attempt_id)

    return _of_revisions(session, session.scalars(given).all())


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

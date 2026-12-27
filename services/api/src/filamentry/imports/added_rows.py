"""What adding a file changed about a model that was there, and putting that back.

A file can move figures, plates, revisions and marks at once. So the undo in the message right
after it takes no step back one by one: it gives every row that changed its old values, and only
while nothing else touched them.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from filamentry.core.clock import utc_now
from filamentry.imports import figure_history, undo_values
from filamentry.imports.locks import Locked, revisions_of
from filamentry.imports.models import (
    Estimate,
    ImportRecord,
    Plate,
    PlateContentRow,
    PlateEvent,
    PlateStateRow,
    ProjectObject,
    RevisionShapeRow,
    Slice,
    SlicerProject,
)
from filamentry.library import service as library

# About the import itself, not about the model.
_OWN_BUSINESS = frozenset({"added_before", "added_state", "gone_at"})


@dataclass(frozen=True)
class RowsThen:
    """The rows of a model at one moment, in the library and here.

    ``locks.lock_model`` comes first: a change by somebody else between two of these would count as
    one that the added file made, and its undo would take that away.
    """

    of_library: library.Rows
    of_imports: library.Rows

    @property
    def state(self) -> str:
        states = (library.state_of_rows(self.of_library), library.state_of_rows(self.of_imports))

        return ".".join(states)


def read(session: Session, model_id: UUID, locked: Locked) -> RowsThen:
    """A plate of another model that comes to hold a part of this one isn't in ``locked``. A later
    lock finds more than this one then, and the undo is refused.
    """
    return RowsThen(
        of_library=library.rows_of_model(session, model_id),
        of_imports=library.read_rows(session, _tables_of(session, model_id, locked)),
    )


def difference(before: RowsThen, after: RowsThen) -> dict[str, Any]:
    """To store with the import."""
    return {
        "library": library.changed_rows(before.of_library, after.of_library),
        "imports": library.changed_rows(before.of_imports, after.of_imports),
    }


def new_plates(before: dict[str, Any]) -> list[UUID]:
    return _new_rows(before["imports"], Plate.__tablename__)


def changed_plates(before: dict[str, Any]) -> list[UUID]:
    """Plates that were there already, and that aren't the same any more."""
    of_plates = (Plate.__tablename__, PlateStateRow.__tablename__)
    touched = {UUID(key[0]) for table, key, _ in before["imports"] if table in of_plates}

    return sorted(touched - set(new_plates(before)))


def new_revisions(before: dict[str, Any]) -> list[UUID]:
    return _new_rows(before["library"], "library_revisions")


def _new_rows(changes: Sequence[library.RowBefore], wanted: str) -> list[UUID]:
    return [UUID(key[0]) for table, key, row in changes if table == wanted and row is None]


def changed_values(model_id: UUID, before: dict[str, Any]) -> list[str]:
    """What the entries about adding the file say that they changed. None of those can be undone by
    itself once all of it was put back."""
    of_plates = (Plate.__tablename__, PlateStateRow.__tablename__)
    found = [
        value
        for table, key, _ in before["imports"]
        if table in of_plates
        for value in _values_of_plate(UUID(key[0]))
    ]
    found += [
        undo_values.object_link(UUID(key[0]))
        for table, key, _ in before["imports"]
        if table == ProjectObject.__tablename__
    ]
    found += library.values_of(model_id, before["library"])

    return sorted(set(found))


def _values_of_plate(plate_id: UUID) -> list[str]:
    return [
        undo_values.plate_contents(plate_id),
        undo_values.plate_estimate(plate_id),
        undo_values.plate_slice(plate_id),
        figure_history.plate_project(plate_id),
    ]


def put_back(session: Session, model_id: UUID, locked: Locked, before: dict[str, Any]) -> None:
    """The caller locked the model, checked its state, and let go of the imports themselves."""
    tables = _tables_of(session, model_id, locked)
    changes = _keep_events(session, before["imports"])
    library.put_rows_back(session, tables, changes)
    _count_on(session, changes)
    library.put_model_back(session, model_id, before["library"])


def _keep_events(session: Session, changes: list[library.RowBefore]) -> list[library.RowBefore]:
    """The events of a plate are never deleted: they are marked as taken back (E20). Those of a
    plate to which nothing had happened before go, as those of a new plate do."""
    of_new_plates = {
        key[0]
        for table, key, row in changes
        if table in (Plate.__tablename__, PlateStateRow.__tablename__) and row is None
    }
    event_ids = [UUID(key[0]) for table, key, _ in changes if table == PlateEvent.__tablename__]
    kept = session.scalars(
        select(PlateEvent.id).where(
            PlateEvent.id.in_(event_ids),
            PlateEvent.plate_id.not_in([UUID(plate_id) for plate_id in of_new_plates]),
        )
    ).all()
    session.execute(update(PlateEvent).where(PlateEvent.id.in_(kept)).values(undone_at=utc_now()))
    stay = {str(event_id) for event_id in kept}

    return [one for one in changes if one[0] != PlateEvent.__tablename__ or one[1][0] not in stay]


def _count_on(session: Session, changes: list[library.RowBefore]) -> None:
    """A next event gets a number after the ones that were taken back."""
    plates = [UUID(key[0]) for table, key, _ in changes if table == PlateStateRow.__tablename__]
    last_number = (
        select(func.max(PlateEvent.number))
        .where(PlateEvent.plate_id == PlateStateRow.plate_id)
        .scalar_subquery()
    )
    session.execute(
        update(PlateStateRow)
        .where(PlateStateRow.plate_id.in_(plates))
        .values(last_number=last_number)
    )
    session.expire_all()


def _tables_of(session: Session, model_id: UUID, locked: Locked) -> list[library.RowsWanted]:
    revisions = revisions_of(session, model_id)
    plates = select(Plate.id).where(
        or_(Plate.model_id == model_id, Plate.id.in_(locked.other_plate_ids))
    )
    projects = select(SlicerProject.id).where(SlicerProject.model_id == model_id)
    wanted = library.RowsWanted

    return [
        wanted(SlicerProject, SlicerProject.model_id == model_id),
        # A plate can get the number of another one of its project.
        wanted(Plate, Plate.id.in_(plates), given_up_first={"project_id": None}),
        wanted(PlateContentRow, PlateContentRow.plate_id.in_(plates)),
        wanted(ProjectObject, ProjectObject.project_id.in_(projects)),
        wanted(Slice, Slice.plate_id.in_(plates), given_up_first={"is_current": False}),
        wanted(Estimate, Estimate.plate_id.in_(plates), given_up_first={"is_in_use": False}),
        wanted(PlateEvent, PlateEvent.plate_id.in_(plates)),
        wanted(PlateStateRow, PlateStateRow.plate_id.in_(plates)),
        wanted(RevisionShapeRow, RevisionShapeRow.revision_id.in_(revisions)),
        # The answer about one file can settle the question of another.
        wanted(
            ImportRecord,
            ImportRecord.id.in_(locked.asking_ids),
            not_compared=_OWN_BUSINESS,
        ),
    ]

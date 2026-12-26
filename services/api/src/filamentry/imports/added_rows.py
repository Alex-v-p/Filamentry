"""What adding a file changed about a model that was there, and putting that back.

A file can move figures, plates, revisions and marks at once. So the undo in the message right
after it takes no step back one by one: it gives every row that changed its old values, and only
while nothing else touched them.
"""

from collections.abc import Collection
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from filamentry.core.clock import utc_now
from filamentry.imports import figure_history, figure_store, undo_values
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
    """The rows of a model at one moment, in the library and here."""

    of_library: library.Rows
    of_imports: library.Rows

    @property
    def state(self) -> str:
        states = (library.state_of_rows(self.of_library), library.state_of_rows(self.of_imports))

        return ".".join(states)


@dataclass(frozen=True)
class Locked:
    """What stays as it is until this transaction ends, besides the model and its own plates.

    Rows of another plate or import that comes to the model meanwhile are not read. So they never
    count as something that the added file brought, and the next lock finds more than this one:
    then the undo is refused.
    """

    other_plate_ids: frozenset[UUID]
    import_ids: frozenset[UUID]


def lock(session: Session, model_id: UUID, added: Collection[UUID] = ()) -> Locked:
    """Before anything is read that an undo relies on. The order is the one of all of this module:
    imports, model, plates.

    ``added``: the imports that are being added, which look after themselves.
    """
    session.flush()
    import_ids = session.scalars(
        select(ImportRecord.id)
        .where(
            or_(ImportRecord.model_id == model_id, ImportRecord.target_model_id == model_id),
            ImportRecord.id.not_in(added),
        )
        .order_by(ImportRecord.id)
        .with_for_update()
    ).all()
    library.lock_models_of_prints(session, model_ids=[model_id])

    own = session.scalars(select(Plate.id).where(Plate.model_id == model_id)).all()
    # A plate of another model can hold a part of this one, and then follows its revision in use.
    holding = session.scalars(
        select(PlateContentRow.plate_id).where(
            PlateContentRow.revision_id.in_(_revisions_of(session, model_id))
        )
    ).all()
    figure_store.lock_plates(session, {*own, *holding})

    return Locked(frozenset(holding) - frozenset(own), frozenset(import_ids))


def read(session: Session, model_id: UUID, locked: Locked) -> RowsThen:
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


def new_items(before: dict[str, Any]) -> list[UUID]:
    """The plates and revisions that the file added."""
    tables = {Plate.__tablename__, "library_revisions"}

    return [
        UUID(key[0])
        for table, key, row in [*before["library"], *before["imports"]]
        if table in tables and row is None
    ]


def changed_values(before: dict[str, Any]) -> list[str]:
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
    found += [library.revision_unused(one) for one in new_items(before)]

    return sorted(set(found))


def _values_of_plate(plate_id: UUID) -> list[str]:
    return [
        undo_values.plate_contents(plate_id),
        undo_values.plate_estimate(plate_id),
        undo_values.plate_slice(plate_id),
        figure_history.plate_project(plate_id),
    ]


def put_back(session: Session, model_id: UUID, locked: Locked, before: dict[str, Any]) -> None:
    """The caller checked the state after ``lock``, and let go of the imports themselves."""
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


def _revisions_of(session: Session, model_id: UUID) -> list[UUID]:
    parts = library.model_context(session, model_id).parts

    return [one.ref.revision_id for part in parts for one in part.revisions]


def _tables_of(session: Session, model_id: UUID, locked: Locked) -> list[library.RowsWanted]:
    revisions = _revisions_of(session, model_id)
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
            ImportRecord.id.in_(locked.import_ids),
            not_compared=_OWN_BUSINESS,
        ),
    ]

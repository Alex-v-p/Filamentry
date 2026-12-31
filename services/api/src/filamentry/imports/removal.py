"""Taking away what this module holds about a model that is deleted for good."""

import hashlib
from collections.abc import Collection, Sequence
from uuid import UUID

from sqlalchemy import ColumnElement, delete, or_, select, true, update
from sqlalchemy.orm import Session

from filamentry.core.errors import ConflictError
from filamentry.imports.contracts import ImportStatus
from filamentry.imports.models import (
    Estimate,
    ImportRecord,
    ModelDraft,
    Plate,
    PlateContentRow,
    PlateEvent,
    PlateStateRow,
    ProjectObject,
    RevisionShapeRow,
    Slice,
    SlicerProject,
    WatchedFile,
)
from filamentry.imports.watched_states import FileState

_BEING_READ = (ImportStatus.QUEUED, ImportStatus.PARSING)


def files_still_used(session: Session, model_id: UUID) -> set[UUID]:
    """Stored files that an import of something else still needs, so the library keeps them."""
    of_others = select(ImportRecord.stored_file_id).where(
        ~_of_model(model_id), ImportRecord.status != ImportStatus.CANCELLED
    )

    return set(session.scalars(of_others))


def remove_model(session: Session, model_id: UUID, revision_ids: Sequence[UUID]) -> None:
    """Deletes its plates, slices, estimates and imports. Nothing in the owner's folders changes.

    Call it before the library deletes the model, in the same transaction. ``revision_ids`` are the
    model's own: a plate of another model can hold one of them.
    """
    being_read = session.scalars(
        select(ImportRecord.id)
        .where(_of_model(model_id), ImportRecord.status.in_(_BEING_READ))
        .with_for_update()
        .limit(1)
    ).first()

    if being_read is not None:
        raise ConflictError(
            "A file of this model is still being read. Delete it when that is done.",
            code="being_added",
        )

    _remove_plates(session, model_id)
    session.execute(delete(PlateContentRow).where(PlateContentRow.revision_id.in_(revision_ids)))
    session.execute(
        update(ProjectObject)
        .where(ProjectObject.revision_id.in_(revision_ids))
        .values(revision_id=None)
    )
    session.execute(delete(RevisionShapeRow).where(RevisionShapeRow.revision_id.in_(revision_ids)))
    _remove_imports(session, model_id)
    _remove_projects(session, model_id)
    _let_go_of_folder(session, model_id)
    session.expire_all()


def plates_state(session: Session, model_id: UUID) -> str:
    """Changes when anything happened to the plates of the model. Reading changes nothing."""
    rows = session.execute(
        select(Plate.id, Plate.version, PlateStateRow.last_number)
        .outerjoin(PlateStateRow, PlateStateRow.plate_id == Plate.id)
        .where(Plate.model_id == model_id)
        .order_by(Plate.id)
    )
    shown = [(str(plate_id), version, number) for plate_id, version, number in rows]

    return hashlib.sha256(repr(shown).encode()).hexdigest()


def has_files_on_their_way(session: Session, model_id: UUID) -> bool:
    """Whether a file was sent to this model that isn't part of it yet, such as a second copy that
    waits for a choice. ``remove_model`` would throw it away."""
    is_dropped = ImportRecord.status.in_((ImportStatus.CANCELLED, ImportStatus.DISCARDED))
    found = session.scalar(
        select(ImportRecord.id)
        .where(
            ImportRecord.model_id.is_(None),
            ImportRecord.target_model_id == model_id,
            ~is_dropped,
        )
        .limit(1)
    )

    return found is not None


def release_imports(
    session: Session, model_id: UUID, *, only: Collection[UUID] | None = None
) -> list[ImportRecord]:
    """Files that are taken back out of a model wait for the owner again, with their drafts.

    ``only``: these files, for a model that stays.
    """
    is_released = ImportRecord.id.in_(only) if only is not None else true()
    records = session.scalars(
        select(ImportRecord)
        .where(ImportRecord.model_id == model_id, ImportRecord.waits_for_owner, is_released)
        .order_by(ImportRecord.id)
        .with_for_update()
    ).all()

    for one in records:
        is_unread = one.found is None and one.reason_code is not None
        one.status = ImportStatus.FAILED if is_unread else ImportStatus.READY
        one.model_id = None
        one.revision_id = None
        one.model_file_id = None
        one.project_id = None
        one.starts_model = False
        one.parts_not_in_file = None
        one.added_at = None
        one.added_state = None
        one.added_before = None
        # Taken out of the list in between: it has to be found there again.
        one.gone_at = None

    session.flush()

    return list(records)


def _of_model(model_id: UUID) -> ColumnElement[bool]:
    """Imports that ended in this model, or were on their way to it."""
    return or_(
        ImportRecord.model_id.is_not_distinct_from(model_id),
        ImportRecord.model_id.is_(None)
        & ImportRecord.target_model_id.is_not_distinct_from(model_id),
    )


def _remove_plates(session: Session, model_id: UUID) -> None:
    plates = select(Plate.id).where(Plate.model_id == model_id)

    # Figures point at their slice, so they go first.
    for table in (PlateEvent, PlateStateRow, Estimate, Slice, PlateContentRow):
        session.execute(delete(table).where(table.plate_id.in_(plates)))

    session.execute(delete(Plate).where(Plate.model_id == model_id))


def _remove_imports(session: Session, model_id: UUID) -> None:
    records = select(ImportRecord.id).where(_of_model(model_id))

    # A copy that was kept elsewhere is no longer a copy of something here.
    session.execute(
        update(ImportRecord)
        .where(ImportRecord.duplicate_of_id.in_(records))
        .values(duplicate_of_id=None)
        .execution_options(synchronize_session=False)
    )
    session.execute(
        delete(ImportRecord).where(_of_model(model_id)).execution_options(synchronize_session=False)
    )
    # Kept until now for the files that were added through them.
    is_empty = ~select(ImportRecord.id).where(ImportRecord.model_draft_id == ModelDraft.id).exists()
    session.execute(
        delete(ModelDraft)
        .where(ModelDraft.model_id == model_id, ModelDraft.saved_at.is_not(None), is_empty)
        .execution_options(synchronize_session=False)
    )


def _remove_projects(session: Session, model_id: UUID) -> None:
    projects = select(SlicerProject.id).where(SlicerProject.model_id == model_id)

    session.execute(delete(ProjectObject).where(ProjectObject.project_id.in_(projects)))
    session.execute(
        update(ImportRecord)
        .where(ImportRecord.project_id.in_(projects))
        .values(project_id=None)
        .execution_options(synchronize_session=False)
    )
    session.execute(delete(SlicerProject).where(SlicerProject.model_id == model_id))


def _let_go_of_folder(session: Session, model_id: UUID) -> None:
    """A file that is still in the folder is offered again as new at the next check (D1)."""
    session.execute(
        delete(WatchedFile).where(
            WatchedFile.model_id == model_id, WatchedFile.state != FileState.ACCEPTED
        )
    )
    session.execute(
        update(WatchedFile)
        .where(WatchedFile.model_id == model_id)
        .values(model_id=None, model_file_id=None)
    )

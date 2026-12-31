"""The one order in which this module locks things, so that no two requests wait in a circle.

1. "imports:adding" (``adding.one_at_a_time``), and then the form of a model page (``ModelDraft``).
2. Imports: first the ones that wait, or waited, for the owner (``lock_files``, or ``lock_drop``
   for the worker), then the others (``open_questions.lock_questions``). Each of the two in ID order
   and in one statement.
3. Models, in ID order. The library locks its model before it changes anything of it.
4. The prints that run (``printer.hold_running_contents``). Only ``catalogue`` and the printer take
   this one: ``catalogue/removal.py`` leads the deletion of a model and the undo of an added file.
5. Plates, in ID order (``figure_store.lock_plates``).

Skip a step, but never go back to an earlier one for something that isn't locked yet. Acts on
figures only take the last step.
"""

from collections.abc import Collection
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from filamentry.core.errors import ConflictError
from filamentry.imports import figure_store
from filamentry.imports.contracts import ImportStatus
from filamentry.imports.models import ImportRecord, Plate, PlateContentRow
from filamentry.library import service as library


@dataclass(frozen=True)
class Locked:
    """What stays as it is until this transaction ends, besides the model and its own plates."""

    # Files with an open question about the model, which adding another file can settle.
    asking_ids: frozenset[UUID]
    # Plates of other models that hold a part of this one, and follow its revision in use.
    other_plate_ids: frozenset[UUID]


def lock_files(session: Session, import_id: UUID, also: Collection[UUID] = ()) -> None:
    """An import that waits, or waited, for the owner, with the files that go with it.

    ``also``: files that went with it before.
    """
    main_id = (
        select(func.coalesce(ImportRecord.goes_with_id, ImportRecord.id))
        .where(ImportRecord.id == import_id)
        .scalar_subquery()
    )
    session.flush()
    session.scalars(
        select(ImportRecord)
        .where(
            or_(
                ImportRecord.id == main_id,
                ImportRecord.goes_with_id == main_id,
                ImportRecord.id.in_(also),
            )
        )
        .order_by(ImportRecord.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()


def lock_drop(session: Session, import_id: UUID) -> None:
    """An import with every file that was dropped with it, because reading one can join them."""
    drop_id = select(ImportRecord.drop_id).where(ImportRecord.id == import_id).scalar_subquery()
    session.flush()
    session.execute(
        select(ImportRecord.id)
        .where(or_(ImportRecord.id == import_id, ImportRecord.drop_id == drop_id))
        .order_by(ImportRecord.id)
        .with_for_update()
    ).all()


def lock_asking(
    session: Session, model_id: UUID, asking_ids: Collection[UUID] | None = None
) -> frozenset[UUID]:
    """The files with an open question about the model, or the ones that had one earlier."""
    has_question = (ImportRecord.model_id == model_id) & ImportRecord.question.is_not(None)
    session.flush()
    asking = session.scalars(
        select(ImportRecord)
        .where(has_question if asking_ids is None else ImportRecord.id.in_(asking_ids))
        .order_by(ImportRecord.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()

    return frozenset(one.id for one in asking)


def lock_model(
    session: Session, model_id: UUID, asking_ids: Collection[UUID] | None = None
) -> Locked:
    """A model with everything that adding a file to it can change.

    ``asking_ids``: instead of the files with an open question now, the ones that had one earlier.
    """
    asking = lock_asking(session, model_id, asking_ids)
    library.lock_models_of_prints(session, model_ids=[model_id])
    check_model_is_there(session, model_id)

    own = set(session.scalars(select(Plate.id).where(Plate.model_id == model_id)))
    holding = set(
        session.scalars(
            select(PlateContentRow.plate_id).where(
                PlateContentRow.revision_id.in_(revisions_of(session, model_id))
            )
        )
    )
    figure_store.lock_plates(session, own | holding)

    return Locked(asking, frozenset(holding - own))


def lock_files_of_model(session: Session, model_id: UUID) -> None:
    """For deleting the model: call it before the model is locked.

    A file that is being read is left out. The worker holds it and may be waiting for the model;
    ``remove_model`` refuses then.
    """
    session.flush()
    session.execute(
        select(ImportRecord.id)
        .where(
            or_(ImportRecord.model_id == model_id, ImportRecord.target_model_id == model_id),
            ImportRecord.status.not_in((ImportStatus.QUEUED, ImportStatus.PARSING)),
        )
        .order_by(ImportRecord.waits_for_owner.desc(), ImportRecord.id)
        .with_for_update()
    ).all()


def check_model_is_there(session: Session, model_id: UUID) -> None:
    """A model can be deleted for good while a page still offers it."""
    if not library.model_summaries(session, [model_id]):
        raise ConflictError("This model is gone. Choose another one.", code="model_gone")


def revisions_of(session: Session, model_id: UUID) -> list[UUID]:
    parts = library.model_context(session, model_id).parts

    return [ref.revision_id for part in parts for one in part.revisions for ref in one.refs]

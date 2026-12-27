"""What the imports module has of the demo data: counting it and taking it away.

No history entry: the demo module writes one for loading and removing as a whole. Watched folders
are never part of the demo data (D9, "Loading"), so nothing here touches one.
"""

from collections.abc import Collection, Mapping, Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import Session

from filamentry.core.signals import Provenance
from filamentry.imports.contracts import ImportStatus, ImportTargetKind
from filamentry.imports.figure_store import lock_plates
from filamentry.imports.locks import lock_files_of_model
from filamentry.imports.models import Estimate, ImportRecord, Plate, PlateContentRow, TurnedDownFile
from filamentry.imports.removal import remove_model


def estimates_added_by_owner(
    session: Session, model_ids: Sequence[UUID], since: datetime
) -> dict[UUID, int]:
    """Per sample model the figures that the owner typed since the demo data was loaded."""
    return dict(
        session.execute(
            select(Plate.model_id, func.count())
            .join(Estimate, Estimate.plate_id == Plate.id)
            .where(
                Plate.model_id.in_(model_ids),
                Estimate.created_at > since,
                Estimate.source == Provenance.MANUAL,
            )
            .group_by(Plate.model_id)
        ).all()
    )


def lock_files(session: Session, model_ids: Collection[UUID]) -> None:
    """The files of the sample models, before those models themselves (``imports/locks.py``).

    One that is being read is left out, as in ``lock_files_of_model``.
    """
    session.flush()
    session.execute(
        select(ImportRecord.id)
        .where(
            or_(
                ImportRecord.model_id.in_(model_ids),
                ImportRecord.target_model_id.in_(model_ids),
            ),
            ImportRecord.status.not_in((ImportStatus.QUEUED, ImportStatus.PARSING)),
        )
        .order_by(ImportRecord.waits_for_owner.desc(), ImportRecord.id)
        .with_for_update()
    ).all()


def lock_sample_plates(session: Session, revisions: Mapping[UUID, Sequence[UUID]]) -> None:
    """After the models: whoever only changes the figures of a plate locks nothing else."""
    revision_ids = [one for of_model in revisions.values() for one in of_model]
    holding_one = select(PlateContentRow.plate_id).where(
        PlateContentRow.revision_id.in_(revision_ids)
    )
    plate_ids = session.scalars(
        select(Plate.id).where(or_(Plate.model_id.in_(revisions), Plate.id.in_(holding_one)))
    ).all()
    lock_plates(session, plate_ids)


def remove_demo(session: Session, revisions: Mapping[UUID, Sequence[UUID]]) -> set[UUID]:
    """Before the library removes its sample models. ``revisions`` are those of each of them.

    Refused while a file of one is being read. Returns the stored files that an import still needs.
    """
    for model_id, revision_ids in revisions.items():
        lock_files_of_model(session, model_id)
        _let_waiting_files_go_on(session, model_id)
        remove_model(session, model_id, revision_ids)

    sample_records = select(ImportRecord.id).where(ImportRecord.is_demo)

    for column in (ImportRecord.duplicate_of_id, ImportRecord.goes_with_id):
        session.execute(
            update(ImportRecord)
            .where(column.in_(sample_records), ImportRecord.is_demo.is_(False))
            .values({column: None})
        )

    session.execute(delete(ImportRecord).where(ImportRecord.is_demo))
    session.execute(delete(TurnedDownFile).where(TurnedDownFile.is_demo))
    session.expire_all()

    return set(
        session.scalars(
            select(ImportRecord.stored_file_id).where(ImportRecord.status != ImportStatus.CANCELLED)
        )
    )


def _let_waiting_files_go_on(session: Session, model_id: UUID) -> None:
    """A file of the owner that was on its way to a sample model isn't part of that model yet. It
    waits on as a new model, instead of being thrown away with the sample."""
    is_dropped = ImportRecord.status.in_((ImportStatus.CANCELLED, ImportStatus.DISCARDED))
    session.execute(
        update(ImportRecord)
        .where(
            ImportRecord.model_id.is_(None),
            ImportRecord.target_model_id == model_id,
            ImportRecord.is_demo.is_(False),
            ~is_dropped,
        )
        .values(
            target_kind=ImportTargetKind.NEW_MODEL, target_model_id=None, target_revision_id=None
        )
    )

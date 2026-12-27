"""Deleting an archived model for good, with everything that only it uses (D1, "Archive")."""

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import ColumnElement, Select, delete, func, or_, select, update
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.core.database import Base
from filamentry.core.errors import ConflictError
from filamentry.core.jobs import enqueue
from filamentry.core.listeners import announce
from filamentry.library import history_text
from filamentry.library.contracts import DeletedFile, DeletionPreview, KeptFile
from filamentry.library.file_changes import forget_removed_files
from filamentry.library.indexing import VISIBLE_TAG_STATES
from filamentry.library.models import (
    Alias,
    CollectionMember,
    DeclinedName,
    Derivative,
    FileFacts,
    FileHold,
    FitRecord,
    Model,
    ModelFilament,
    ModelFile,
    Part,
    PrintRecord,
    RecentSearch,
    RelatedModels,
    RemovedFile,
    Revision,
    SearchWord,
    SourceLink,
    StoredFile,
    Tag,
    TagProposal,
    UndoRow,
)
from filamentry.library.originals import REMOVE_JOB
from filamentry.library.outcomes import load_prints
from filamentry.library.records import get_model, log, model_item


def deletion_preview(
    session: Session, model_id: UUID, *, still_used: Collection[UUID] = ()
) -> DeletionPreview:
    """What goes and what stays. ``still_used`` are stored files that another module refers to."""
    model = get_model(session, model_id)
    references = _references(session, model.id)
    kept = _kept_files(session, model.id, references, still_used)
    sizes = {
        row.id: row.size_bytes
        for row in session.scalars(
            select(StoredFile).where(StoredFile.id.in_([one.stored_file_id for one in references]))
        )
    }
    # The same bytes can be in the model under more than one name.
    names = {one.stored_file_id: one.display_name for one in reversed(references)}

    return DeletionPreview(
        model_id=model.id,
        model_name=model.name,
        tags=_count(session, Tag, Tag.model_id == model.id, Tag.state.in_(VISIBLE_TAG_STATES)),
        revisions=_count(session, Revision, Revision.id.in_(_revisions_of(model.id))),
        prints=len(load_prints(session, [model.id]).get(model.id, [])),
        files_deleted=tuple(
            DeletedFile(name, sizes[stored_id])
            for stored_id, name in names.items()
            if stored_id not in kept
        ),
        files_kept=tuple(
            KeptFile(name, kept[stored_id])
            for stored_id, name in names.items()
            if stored_id in kept
        ),
        is_in_watched_folder=any(
            one.watched_path is not None and one.missing_since is None for one in references
        ),
    )


@dataclass(frozen=True)
class ModelDeleted:
    """For the modules that keep something about a model and may not be called by the library."""

    model_id: UUID


def delete_model(
    session: Session, actor: Actor, model_id: UUID, *, still_used: Collection[UUID] = ()
) -> None:
    """Deletes it completely or not at all. It has no undo.

    Whether it is in an open project, in the plan or printing now is up to the caller, which also
    removes what other modules hold about it, in the same transaction and before this. The prints
    themselves belong to the printer module and stay.

    Files disappear from the disk only after the transaction is stored, by a job.
    """
    model = get_model(session, model_id, lock=True)

    if model.archived_at is None:
        raise ConflictError("Archive this model before deleting it for good.", code="not_archived")

    references = _references(session, model.id)
    kept = _kept_files(session, model.id, references, still_used)
    unused = {one.stored_file_id for one in references} - kept.keys()
    prints = len(load_prints(session, [model.id]).get(model.id, []))
    item = model_item(model)
    words = history_text.model_deleted(item, prints)
    log(
        session,
        actor,
        "model.deleted",
        item,
        words.sentence,
        words.detail,
        models=[item],
        can_undo=False,
    )
    _delete_rows(session, model.id)
    announce(session, ModelDeleted(model.id))

    for stored_id in sorted(unused):
        _delete_stored_file(session, stored_id)


def _references(session: Session, model_id: UUID) -> Sequence[ModelFile]:
    return session.scalars(
        select(ModelFile)
        .where(ModelFile.model_id == model_id)
        .order_by(ModelFile.created_at, ModelFile.id)
    ).all()


def _revisions_of(model_id: UUID) -> Select[UUID]:
    return (
        select(Revision.id).join(Part, Part.id == Revision.part_id).where(Part.model_id == model_id)
    )


def _count(session: Session, table: type[Base], *conditions: ColumnElement[bool]) -> int:
    query = select(func.count()).select_from(table).where(*conditions)

    return session.scalar(query) or 0


def _kept_files(
    session: Session,
    model_id: UUID,
    references: Sequence[ModelFile],
    still_used: Collection[UUID],
) -> dict[UUID, tuple[str, ...]]:
    """The stored files that stay, each with the names of the other models that use it."""
    stored_ids = {one.stored_file_id for one in references}
    kept: dict[UUID, tuple[str, ...]] = dict.fromkeys(stored_ids & set(still_used), ())

    for stored_id in session.scalars(
        select(FileHold.stored_file_id).where(FileHold.stored_file_id.in_(stored_ids))
    ):
        kept[stored_id] = ()

    for stored_id, name in session.execute(
        select(ModelFile.stored_file_id, Model.name)
        .join(Model, Model.id == ModelFile.model_id)
        .where(ModelFile.stored_file_id.in_(stored_ids), Model.id != model_id)
        .group_by(ModelFile.stored_file_id, Model.id)
        .order_by(Model.name, Model.id)
    ):
        kept[stored_id] = (*kept.get(stored_id, ()), name)

    return kept


def _delete_rows(session: Session, model_id: UUID) -> None:
    session.flush()
    revisions = _revisions_of(model_id)
    removed_files = session.scalars(
        select(RemovedFile.model_file_id).where(RemovedFile.model_id == model_id)
    ).all()
    forget_removed_files(session, removed_files)
    session.execute(
        delete(RelatedModels).where(
            or_(RelatedModels.first_id == model_id, RelatedModels.second_id == model_id)
        )
    )
    session.execute(
        update(RecentSearch)
        .where(RecentSearch.opened_model_id == model_id)
        .values(opened_model_id=None)
    )
    session.execute(delete(FitRecord).where(FitRecord.revision_id.in_(revisions)))

    for table in (
        SearchWord,
        UndoRow,
        DeclinedName,
        SourceLink,
        CollectionMember,
        Alias,
        TagProposal,
        Tag,
        PrintRecord,
        ModelFile,
        ModelFilament,
    ):
        session.execute(delete(table).where(table.model_id == model_id))

    # A revision that became part of another one refers to it.
    session.execute(update(Revision).where(Revision.id.in_(revisions)).values(merged_into_id=None))
    session.execute(delete(Revision).where(Revision.id.in_(revisions)))
    # A merged part refers to the one it went into.
    session.execute(update(Part).where(Part.model_id == model_id).values(merged_into_id=None))
    session.execute(delete(Part).where(Part.model_id == model_id))
    session.execute(delete(Model).where(Model.id == model_id))
    session.expire_all()


def _delete_stored_file(session: Session, stored_id: UUID) -> None:
    stored = session.get_one(StoredFile, stored_id)
    derived = session.scalars(
        select(Derivative.path).where(Derivative.stored_file_id == stored_id)
    ).all()
    enqueue(session, REMOVE_JOB, {"sha256": stored.sha256, "derived": list(derived)})

    for table in (Derivative, FileFacts):
        session.execute(delete(table).where(table.stored_file_id == stored_id))

    session.execute(delete(StoredFile).where(StoredFile.id == stored_id))

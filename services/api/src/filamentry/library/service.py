"""Public functions of the library module. Other modules call these, never the tables."""

from collections.abc import Sequence
from pathlib import Path
from typing import Any, BinaryIO
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import ActivityEvent, Actor
from filamentry.core.clock import utc_now
from filamentry.core.errors import NotFoundError
from filamentry.core.ids import new_id
from filamentry.library import storage
from filamentry.library.contracts import (
    DerivativeKind,
    FitResult,
    GeometryFacts,
    LibraryQuery,
    ModelContext,
    NewModel,
    NewModelFile,
    NewRevision,
    PrintFact,
    RevisionRef,
    SearchHit,
    StoredFileInfo,
    TagSuggestion,
)
from filamentry.library.models import Derivative, Model, ModelFile, Revision, StoredFile


def store_file(session: Session, stream: BinaryIO, max_bytes: int | None = None) -> StoredFileInfo:
    """Keeps the original bytes once and returns their record."""
    stored = storage.store_original(stream, max_bytes)
    session.execute(
        insert(StoredFile)
        .values(
            id=new_id(), sha256=stored.sha256, size_bytes=stored.size_bytes, created_at=utc_now()
        )
        .on_conflict_do_nothing(index_elements=[StoredFile.sha256])
    )
    row = session.execute(select(StoredFile).where(StoredFile.sha256 == stored.sha256)).scalar_one()

    return StoredFileInfo(id=row.id, sha256=row.sha256, size_bytes=row.size_bytes)


def stored_file_path(session: Session, stored_file_id: UUID) -> Path:
    """The original on disk, for reading only."""
    row = session.get(StoredFile, stored_file_id)

    if row is None:
        raise NotFoundError("This file is not in the library.")

    return storage.original_path(row.sha256)


def create_model(session: Session, actor: Actor, new: NewModel) -> UUID:
    model = Model(
        name=new.name,
        description=new.description,
        creator=new.creator,
        origin=new.origin,
        source_url=new.source_url,
        licence=new.licence,
        notes=new.notes,
    )
    session.add(model)
    session.flush()
    # B3 adds tags, aliases and collections together with their tables.
    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="library.model_created",
            target_type="model",
            target_id=model.id,
            target_label=model.name,
            summary=f"Added model “{model.name}”",
        ),
    )

    return model.id


def add_revision(session: Session, actor: Actor, new: NewRevision) -> UUID:
    model = session.get(Model, new.model_id)

    if model is None:
        raise NotFoundError("This model does not exist.")

    revision = Revision(model_id=model.id, label=new.label, notes=new.notes, fit=new.fit)
    session.add(revision)
    session.flush()
    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="library.revision_added",
            target_type="revision",
            target_id=revision.id,
            target_label=f"{model.name} · {revision.label}",
            summary=f"Added revision “{revision.label}” to “{model.name}”",
        ),
    )

    return revision.id


def attach_file(session: Session, actor: Actor, new: NewModelFile) -> UUID:
    """Adds a named reference to stored bytes. The caller queues parsing when it is a model."""
    reference = ModelFile(
        revision_id=new.revision_id,
        stored_file_id=new.stored_file_id,
        display_name=new.display_name,
        role=new.role,
        watched_path=new.watched_path,
    )
    session.add(reference)
    session.flush()
    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="library.file_attached",
            target_type="revision",
            target_id=new.revision_id,
            target_label=new.display_name,
            summary=f"Attached “{new.display_name}”",
        ),
    )

    return reference.id


def record_derivative(
    session: Session,
    stored_file_id: UUID,
    kind: DerivativeKind,
    relative_path: str,
    media_type: str,
    details: dict[str, Any] | None = None,
) -> None:
    """Registers a rebuilt derived file; the newest one per kind wins."""
    now = utc_now()
    values = {"path": relative_path, "media_type": media_type, "details": details or {}}
    session.execute(
        insert(Derivative)
        .values(
            id=new_id(),
            stored_file_id=stored_file_id,
            kind=kind,
            created_at=now,
            updated_at=now,
            **values,
        )
        .on_conflict_do_update(
            index_elements=[Derivative.stored_file_id, Derivative.kind],
            set_={**values, "updated_at": now},
        )
    )


def revision_refs(session: Session, revision_ids: Sequence[UUID]) -> dict[UUID, RevisionRef]:
    """Names and fit for the given revisions; unknown IDs are left out."""
    rows = session.execute(
        select(Revision, Model)
        .join(Model, Model.id == Revision.model_id)
        .where(Revision.id.in_(revision_ids))
    ).all()

    return {
        revision.id: RevisionRef(
            model_id=model.id,
            model_name=model.name,
            revision_id=revision.id,
            revision_label=revision.label,
            fit=FitResult(revision.fit),
        )
        for revision, model in rows
    }


def record_geometry(session: Session, stored_file_id: UUID, facts: GeometryFacts) -> None:
    """Stores the measured size of a model file (called by imports after parsing)."""
    raise NotImplementedError("B3")


def record_parse_problem(session: Session, stored_file_id: UUID, message: str) -> None:
    """Marks a file whose preview or geometry failed. The library record stays usable."""
    raise NotImplementedError("B3")


def mark_file_missing(session: Session, model_file_id: UUID, missing: bool) -> None:
    """A watched file disappeared or came back. Its metadata and stored bytes stay."""
    raise NotImplementedError("B3")


def record_print(session: Session, fact: PrintFact) -> None:
    """Remembers a finished attempt for search, ranking and history. Idempotent per attempt."""
    raise NotImplementedError("B3")


def suggest_tag(session: Session, suggestion: TagSuggestion) -> None:
    """Stores a pending suggestion. A tag the owner rejected, removed or locked stays decided."""
    raise NotImplementedError("B3")


def decide_tag(session: Session, actor: Actor, proposal_id: UUID, *, accept: bool) -> None:
    """Applies the owner's decision on a suggested tag. Repeating it changes nothing."""
    raise NotImplementedError("B3")


def search(
    session: Session, query: LibraryQuery, *, limit: int = 50, offset: int = 0
) -> tuple[list[SearchHit], int]:
    """Best matches first, and the total. Works without AI."""
    raise NotImplementedError("B3")


def model_context(session: Session, model_id: UUID) -> ModelContext:
    raise NotImplementedError("B3")

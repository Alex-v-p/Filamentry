"""Stored originals, the named references to them and what was derived from them."""

from collections.abc import Sequence
from decimal import Decimal
from pathlib import Path
from typing import Any, BinaryIO
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from filamentry.activity.contracts import APP, ActivityOutcome, Actor, LinkedItem
from filamentry.core.clock import utc_now
from filamentry.core.errors import NotFoundError
from filamentry.core.ids import new_id
from filamentry.library import history_text, storage
from filamentry.library.contracts import (
    DerivativeKind,
    FileRole,
    GeometryFacts,
    NewModelFile,
    SizeUnit,
    StoredFileInfo,
)
from filamentry.library.indexing import reindex
from filamentry.library.models import (
    Derivative,
    FileFacts,
    FileHold,
    ModelFile,
    Revision,
    StoredFile,
)
from filamentry.library.originals import hold_bytes
from filamentry.library.records import (
    file_item,
    get_model,
    get_model_file,
    get_revision,
    is_demo_being_loaded,
    log,
    model_item,
    moment_of_change,
    part_item,
    revision_item,
    revision_owner,
)
from filamentry.library.text import clean_label

# Millimetres per unit, under the names that 3MF and the preview use.
MILLIMETRES = {
    "micron": Decimal("0.001"),
    "mm": Decimal(1),
    "millimeter": Decimal(1),
    "cm": Decimal(10),
    "centimeter": Decimal(10),
    "in": Decimal("25.4"),
    "inch": Decimal("25.4"),
    "ft": Decimal("304.8"),
    "foot": Decimal("304.8"),
    "m": Decimal(1000),
    "meter": Decimal(1000),
}


def size_in_mm(
    facts: FileFacts | None, unit: str | None
) -> tuple[Decimal, Decimal, Decimal] | None:
    """None when a side or the unit is unknown."""
    if facts is None or facts.size_x is None or facts.size_y is None or facts.size_z is None:
        return None

    scale = MILLIMETRES.get(unit or "")

    if scale is None:
        return None

    return facts.size_x * scale, facts.size_y * scale, facts.size_z * scale


def store_file(session: Session, stream: BinaryIO, max_bytes: int | None = None) -> StoredFileInfo:
    """Keeps the original bytes once and returns their record."""
    stored = storage.store_original(
        stream, max_bytes, before_placing=lambda sha256: hold_bytes(session, sha256)
    )
    session.execute(
        insert(StoredFile)
        .values(
            id=new_id(), sha256=stored.sha256, size_bytes=stored.size_bytes, created_at=utc_now()
        )
        .on_conflict_do_nothing(index_elements=[StoredFile.sha256])
    )
    row = session.execute(select(StoredFile).where(StoredFile.sha256 == stored.sha256)).scalar_one()

    return StoredFileInfo(id=row.id, sha256=row.sha256, size_bytes=row.size_bytes)


def get_stored_file(session: Session, stored_file_id: UUID) -> StoredFile:
    row = session.get(StoredFile, stored_file_id)

    if row is None:
        raise NotFoundError("This file is not in the library.")

    return row


def stored_file_path(session: Session, stored_file_id: UUID, *, lock: bool = False) -> Path:
    """The original on disk, for reading only."""
    sha256 = get_stored_file(session, stored_file_id).sha256

    if lock:
        hold_bytes(session, sha256)
        if session.scalar(select(StoredFile.id).where(StoredFile.id == stored_file_id)) is None:
            raise NotFoundError("This file is not in the library.")

    return storage.original_path(sha256)


def hold_file(session: Session, stored_file_id: UUID, holder_type: str, holder_id: UUID) -> None:
    """Says that a record of another module uses these bytes, so they are never unused.

    A holder has one file: holding another one lets go of the first.
    """
    get_stored_file(session, stored_file_id)
    session.execute(
        insert(FileHold)
        .values(
            holder_type=holder_type,
            holder_id=holder_id,
            stored_file_id=stored_file_id,
            created_at=utc_now(),
        )
        .on_conflict_do_update(
            index_elements=[FileHold.holder_type, FileHold.holder_id],
            set_={"stored_file_id": stored_file_id},
        )
    )


def attach_file(
    session: Session, actor: Actor, new: NewModelFile, *, record_event: bool = True
) -> UUID:
    """Adds a named reference to stored bytes. The caller queues parsing when it is a model.

    The same bytes under the same name in the same place are one reference.

    ``record_event`` False: the model was made from this file, and its own entry says so.
    """
    model = get_model(session, new.model_id, lock=True)
    get_stored_file(session, new.stored_file_id)
    belongs_to: list[LinkedItem] = []

    if new.revision_id is not None:
        revision = get_revision(session, new.revision_id)
        owner, part = revision_owner(session, revision)

        if owner.id != model.id:
            raise NotFoundError("This revision does not belong to the model.")

        belongs_to = [revision_item(model, part, revision), part_item(model, part)]

    name = clean_label(new.display_name, "A file name")
    existing = session.scalar(
        select(ModelFile.id).where(
            ModelFile.model_id == model.id,
            ModelFile.revision_id.is_not_distinct_from(new.revision_id),
            ModelFile.stored_file_id == new.stored_file_id,
            ModelFile.display_name == name,
            ModelFile.watched_path.is_not_distinct_from(new.watched_path),
        )
    )

    if existing is not None:
        return existing

    reference = ModelFile(
        model_id=model.id,
        revision_id=new.revision_id,
        stored_file_id=new.stored_file_id,
        display_name=name,
        role=new.role,
        watched_path=new.watched_path,
        created_at=moment_of_change(),
    )
    session.add(reference)
    session.flush()

    if record_event:
        item = model_item(model)
        words = history_text.file_added(item, name)
        log(
            session,
            actor,
            "file.attached",
            item,
            words.sentence,
            words.detail,
            models=[item],
            items=[file_item(reference), *belongs_to],
            can_undo=False,
        )

    reindex(session, model.id)

    return reference.id


def mark_file_missing(
    session: Session, model_file_id: UUID, missing: bool, *, record_event: bool = True
) -> None:
    """A watched file disappeared or came back. Its metadata and stored bytes stay.

    ``record_event`` False: it came back under another name, which the caller records.
    """
    reference = get_model_file(session, model_file_id)

    if missing == (reference.missing_since is not None):
        return

    reference.missing_since = utc_now() if missing else None

    if not record_event:
        return

    item = model_item(get_model(session, reference.model_id))
    name = reference.display_name
    words = history_text.file_missing(name) if missing else history_text.file_returned(name)
    log(
        session,
        APP,
        "file.missing" if missing else "file.returned",
        item,
        words.sentence,
        words.detail,
        models=[item],
        items=[file_item(reference)],
        can_undo=False,
        outcome=ActivityOutcome.FAILED if missing else ActivityOutcome.SUCCEEDED,
    )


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


def _upsert_facts(session: Session, stored_file_id: UUID, values: dict[str, Any]) -> None:
    get_stored_file(session, stored_file_id)
    session.execute(
        insert(FileFacts)
        .values(stored_file_id=stored_file_id, **values)
        .on_conflict_do_update(index_elements=[FileFacts.stored_file_id], set_=values)
        .execution_options(populate_existing=True)
    )


def record_geometry(session: Session, stored_file_id: UUID, facts: GeometryFacts) -> None:
    """Stores the measured size of a model file (called by imports after parsing)."""
    _upsert_facts(
        session,
        stored_file_id,
        {
            "size_x": facts.size_x,
            "size_y": facts.size_y,
            "size_z": facts.size_z,
            "unit": facts.unit,
            "unit_provenance": facts.unit_provenance,
            "triangle_count": facts.triangle_count,
            "component_count": facts.component_count,
            "is_closed": facts.is_closed,
            "plate_sizes": [[str(side) for side in one] for one in facts.plate_sizes] or None,
            "problem": None,
        },
    )

    if is_demo_being_loaded() and facts.unit is None:
        _leave_unit_open(session, stored_file_id)


def _leave_unit_open(session: Session, stored_file_id: UUID) -> None:
    """The one sample file without a unit stands for a size that nobody knows (D1, "Size").

    STOPGAP: the sample data itself should say that the owner answered "I don't know"
    (``DemoRevision`` and ``demo/seed.py``). Remove this once it does.
    """
    revision_ids = select(ModelFile.revision_id).where(
        ModelFile.stored_file_id == stored_file_id, ModelFile.revision_id.is_not(None)
    )

    for revision in session.scalars(select(Revision).where(Revision.id.in_(revision_ids))):
        revision.unit_choice = SizeUnit.UNKNOWN


def record_parse_problem(session: Session, stored_file_id: UUID, message: str) -> None:
    """Marks a file whose preview or geometry failed. The library record stays usable."""
    _upsert_facts(session, stored_file_id, {"problem": message})


def file_facts(session: Session, stored_file_ids: Sequence[UUID]) -> dict[UUID, FileFacts]:
    rows = session.scalars(
        select(FileFacts)
        .where(FileFacts.stored_file_id.in_(stored_file_ids))
        .execution_options(populate_existing=True)
    )

    return {row.stored_file_id: row for row in rows}


def pictured_files(references: Sequence[ModelFile], in_use: set[UUID]) -> list[ModelFile]:
    """The files that can stand for the model: the owner's choice, then those of the revisions in
    use, and models before images."""
    pictured = [one for one in references if one.role in (FileRole.MODEL, FileRole.IMAGE)]

    return sorted(
        pictured,
        key=lambda one: (
            not one.is_cover,
            one.revision_id not in in_use,
            one.role != FileRole.MODEL,
        ),
    )


def model_files_of(session: Session, model_ids: Sequence[UUID]) -> list[tuple[UUID, str]]:
    """The stored file and name of every model file of these models."""
    rows = session.execute(
        select(ModelFile.stored_file_id, ModelFile.display_name)
        .where(ModelFile.model_id.in_(model_ids), ModelFile.role == FileRole.MODEL)
        .order_by(ModelFile.created_at, ModelFile.id)
    )

    return [(stored_file_id, name) for stored_file_id, name in rows]


def is_previewable(session: Session, stored_file_id: UUID) -> bool:
    """Whether some reference to these bytes is of a kind that gets pictures."""
    return (
        session.scalar(
            select(ModelFile.id)
            .where(
                ModelFile.stored_file_id == stored_file_id,
                ModelFile.role.in_([FileRole.MODEL, FileRole.IMAGE]),
            )
            .limit(1)
        )
        is not None
    )


def get_derivative(
    session: Session, stored_file_id: UUID, kind: DerivativeKind
) -> Derivative | None:
    return session.scalar(
        select(Derivative).where(
            Derivative.stored_file_id == stored_file_id, Derivative.kind == kind
        )
    )

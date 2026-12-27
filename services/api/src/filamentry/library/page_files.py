"""The rows of "Files and sources" on the page of a model (D2, "Order")."""

from collections import defaultdict
from collections.abc import Collection, Mapping
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, aliased

from filamentry.library.files import file_facts
from filamentry.library.models import FileFacts, Model, ModelFile, Part, Revision, StoredFile
from filamentry.library.records import get_model
from filamentry.library.schemas import SameFile
from filamentry.library.schemas_page import FileKind, FileState, LibraryFileRow
from filamentry.library.summaries import collections_by_model

# The longest ending first: a sliced file is no project.
_KINDS = {
    ".gcode.3mf": FileKind.SLICED,
    ".3mf": FileKind.PROJECT,
    ".gcode": FileKind.GCODE,
    ".stl": FileKind.STL,
    ".jpg": FileKind.PICTURE,
    ".jpeg": FileKind.PICTURE,
    ".png": FileKind.PICTURE,
    ".webp": FileKind.PICTURE,
    ".heic": FileKind.PICTURE_WITHOUT_VIEW,
    ".heif": FileKind.PICTURE_WITHOUT_VIEW,
    ".svg": FileKind.PICTURE_WITHOUT_VIEW,
}
_TO_PRINT = {FileKind.PROJECT, FileKind.SLICED, FileKind.GCODE, FileKind.STL}


def files_of_page(session: Session, model_id: UUID) -> list[LibraryFileRow]:
    """First what can be printed or sliced, then the rest, each the newest first.

    The files of a deleted revision are left out.
    """
    model = get_model(session, model_id)
    own = aliased(Revision)
    rows = session.execute(
        select(ModelFile, StoredFile.size_bytes, Revision.id, Revision.label, Part.name)
        .join(StoredFile, StoredFile.id == ModelFile.stored_file_id)
        .outerjoin(own, own.id == ModelFile.revision_id)
        # Under the revision that its own one became part of, when parts were merged.
        .outerjoin(Revision, Revision.id == func.coalesce(own.merged_into_id, own.id))
        .outerjoin(Part, Part.id == Revision.part_id)
        .where(
            ModelFile.model_id == model.id,
            or_(ModelFile.revision_id.is_(None), Revision.archived_at.is_(None)),
        )
        .order_by(ModelFile.created_at.desc(), ModelFile.id.desc())
    ).all()
    stored_ids = {reference.stored_file_id for reference, *_ in rows}
    facts = file_facts(session, sorted(stored_ids))
    same = _same_files(session, model.id, stored_ids)
    found = [
        _row(
            reference,
            facts.get(reference.stored_file_id),
            size_bytes=size_bytes,
            revision_id=revision_id,
            revision_label=label,
            part_name=part_name,
            same_file=same[reference.stored_file_id],
        )
        for reference, size_bytes, revision_id, label, part_name in rows
    ]

    return sorted(found, key=lambda one: not one.can_print_or_slice)


def _row(
    reference: ModelFile,
    facts: FileFacts | None,
    *,
    size_bytes: int,
    revision_id: UUID | None,
    revision_label: str | None,
    part_name: str | None,
    same_file: list[SameFile],
) -> LibraryFileRow:
    kind = _kind_of(reference.display_name)
    problem = facts.problem if facts else None
    is_unreadable = facts is not None and problem is not None and facts.size_x is None

    if reference.missing_since is not None:
        state = FileState.MISSING
    else:
        state = FileState.NOT_READ if is_unreadable else FileState.READY

    return LibraryFileRow(
        id=reference.id,
        stored_file_id=reference.stored_file_id,
        name=reference.display_name,
        kind=kind,
        can_print_or_slice=kind in _TO_PRINT,
        revision_id=revision_id,
        revision_label=revision_label,
        part_name=part_name,
        added_at=reference.created_at,
        size_bytes=size_bytes,
        is_cover=reference.is_cover,
        state=state,
        missing_since=reference.missing_since,
        problem=problem,
        watched_path=reference.watched_path,
        same_file=same_file,
    )


def _kind_of(name: str) -> FileKind:
    lowered = name.lower()

    return next((kind for end, kind in _KINDS.items() if lowered.endswith(end)), FileKind.OTHER)


def _same_files(
    session: Session, model_id: UUID, stored_file_ids: Collection[UUID]
) -> Mapping[UUID, list[SameFile]]:
    rows = session.execute(
        select(ModelFile.stored_file_id, Model.id, Model.name)
        .join(Model, Model.id == ModelFile.model_id)
        .where(ModelFile.stored_file_id.in_(stored_file_ids), Model.id != model_id)
        .distinct()
        .order_by(Model.name, Model.id)
    ).all()
    collections = collections_by_model(session, sorted({other_id for _, other_id, _ in rows}))
    by_file: dict[UUID, list[SameFile]] = defaultdict(list)

    for stored_file_id, other_id, name in rows:
        by_file[stored_file_id].append(
            SameFile(
                model_id=other_id,
                model_name=name,
                collections=[one.name for one in collections[other_id]],
            )
        )

    return by_file

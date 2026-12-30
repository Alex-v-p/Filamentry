"""File the unchanged original first. Read its facts into the same entry later."""

from collections import defaultdict
from collections.abc import Collection
from pathlib import PurePosixPath
from uuid import UUID

from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import APP, Actor
from filamentry.imports import attaching, gcode_names, pairing
from filamentry.imports.contracts import ImportStatus
from filamentry.imports.drops.models import Drop, DropItem
from filamentry.imports.drops.schemas import UploadReceipt
from filamentry.imports.folders.drops import Drops
from filamentry.imports.models import ImportRecord, Plate, WatchedFile
from filamentry.imports.parsing.types import FileContainer, ParsedFile
from filamentry.imports.values import file_stem
from filamentry.imports.watched_states import FileState
from filamentry.library import service as library
from filamentry.library.contracts import FileRole, NewModelFile

MODEL_CHANGED = "model_changed"
MODEL_CHANGED_DETAIL = "The original is saved. Review its parts before adding the plates."


def place_original(
    session: Session, record: ImportRecord, actor: Actor, *, collection: str | None
) -> None:
    record.automatic = True
    record.waits_for_owner = False
    record.new_model_name = gcode_names.guessed_name(record.file_name, None)
    attaching.attach_to_new_model(session, record, None, actor, collection=collection)
    remember_state(session, record)


def model_state(session: Session, record: ImportRecord) -> str:
    from filamentry.imports.removal import plates_state

    model_id = record.model_id

    if model_id is None:
        return ""

    return f"{library.state_of_new_model(session, model_id)}.{plates_state(session, model_id)}"


def remember_state(session: Session, record: ImportRecord) -> None:
    record.added_state = model_state(session, record)


def enrich(session: Session, record: ImportRecord, parsed: ParsedFile, actor: Actor) -> bool:
    model_id = record.model_id

    if model_id is None or not _can_attach_original(session, record, model_id):
        return False

    # A rename or other edit can coexist with enrichment. It still prevents batch Undo.
    can_undo = record.added_state == model_state(session, record)
    attaching.attach(session, record, parsed, model_id, actor=actor)

    if can_undo:
        remember_state(session, record)

    return True


def _can_attach_original(session: Session, record: ImportRecord, model_id: UUID) -> bool:
    parts = library.parts_of(session, model_id)

    if len(parts) != 1 or parts[0].best_revision is not None:
        return False

    if session.scalar(select(Plate.id).where(Plate.model_id == model_id).limit(1)) is not None:
        return False

    # Moving the original into a revision is safe only while it is still an unassigned file here.
    return any(
        file.id == record.model_file_id
        and file.stored_file_id == record.stored_file_id
        and file.revision_id is None
        for file in library.files_of_page(session, model_id)
    )


def resume_watched_groups(session: Session, folder_id: UUID, drops: Drops) -> None:
    session.flush()
    groups = (
        select(ImportRecord.watched_path, Drop.id)
        .join(Drop, Drop.id == ImportRecord.drop_id)
        .join(
            WatchedFile,
            and_(
                WatchedFile.folder_id == ImportRecord.folder_id,
                WatchedFile.path == ImportRecord.watched_path,
                WatchedFile.stored_file_id == ImportRecord.stored_file_id,
            ),
        )
        .where(
            ImportRecord.folder_id == folder_id,
            ImportRecord.automatic,
            ImportRecord.gone_at.is_(None),
            ~Drop.finished,
            WatchedFile.state == FileState.IMPORTED,
            ~WatchedFile.is_displaced,
            ~WatchedFile.is_gone,
        )
        .order_by(Drop.id)
    )

    for path, drop_id in session.execute(groups):
        if path is not None:
            drops.resume(path, drop_id)


def seal_watched_groups(session: Session, drop_ids: Collection[UUID]) -> list[UUID]:
    """A completed scan knows the full group of arrivals, as a finished upload does."""
    if not drop_ids:
        return []

    groups: defaultdict[UUID, list[ImportRecord]] = defaultdict(list)

    for record in session.scalars(
        select(ImportRecord).where(
            ImportRecord.drop_id.in_(drop_ids),
            ImportRecord.automatic,
            ImportRecord.watched_path.is_not(None),
        )
    ):
        if record.drop_id is not None:
            groups[record.drop_id].append(record)

    sealed = []

    for drop_id, records in sorted(groups.items()):
        drop = session.get(Drop, drop_id)

        if drop is not None and drop.finished:
            continue

        if drop is None:
            if len(records) < 2:
                continue

            drop = Drop(id=drop_id)
            session.add(drop)

        drop.expected_count = len(records)
        drop.finished = True
        session.flush()

        for record in records:
            receipt = UploadReceipt(
                stored=True, file_id=record.model_file_id, entry_id=record.model_id
            )
            session.add(
                DropItem(
                    drop_id=drop_id,
                    item_id=record.id,
                    request_key=str(record.id),
                    receipt={"id": str(record.id), **receipt.model_dump(mode="json")},
                    file_name=record.file_name,
                    relative_path=record.watched_path,
                )
            )

        sealed.append(drop_id)

    return sealed


def associate_drop(session: Session, drop_id: UUID) -> None:
    """Link clearly named companions as extra downloads after all the originals are known.

    A name can help find the companion. It is not evidence that a slice prints a given
    revision or should supply its planning figures.
    """
    drop = session.get(Drop, drop_id)

    if drop is None or not drop.finished or drop.undone:
        return

    session.flush()
    in_drop = (
        ImportRecord.drop_id == drop_id,
        ImportRecord.automatic,
        ImportRecord.gone_at.is_(None),
    )
    active = (ImportStatus.QUEUED, ImportStatus.PARSING)
    pending = select(ImportRecord.id).where(*in_drop, ImportRecord.status.in_(active)).limit(1)

    if session.scalar(pending) is not None:
        return

    records = list(
        session.scalars(
            select(ImportRecord)
            .where(*in_drop)
            .order_by(ImportRecord.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    )
    if any(record.status in active for record in records):
        return

    paths = {
        UUID(item.receipt["id"]): PurePosixPath(item.relative_path or item.file_name)
        for item in session.scalars(select(DropItem).where(DropItem.drop_id == drop_id))
        if item.receipt["stored"]
    }
    groups: defaultdict[tuple[PurePosixPath, str], list[ImportRecord]] = defaultdict(list)

    for record in records:
        if path := paths.get(record.id):
            groups[path.parent, file_stem(path.name).casefold()].append(record)

    matches = [match for group in groups.values() if (match := _companions(group))]
    target_ids = {target.model_id for target, _ in matches if target.model_id is not None}
    library.lock_models_of_prints(session, model_ids=target_ids)

    for target, companions in matches:
        model_id = target.model_id

        if model_id is None or target.added_state != model_state(session, target):
            continue

        for companion in companions:
            library.attach_file(
                session,
                APP,
                NewModelFile(
                    model_id=model_id,
                    revision_id=None,
                    stored_file_id=companion.stored_file_id,
                    display_name=companion.file_name,
                    role=FileRole(companion.role),
                ),
                record_event=False,
            )

        remember_state(session, target)


def _companions(records: list[ImportRecord]) -> tuple[ImportRecord, list[ImportRecord]] | None:
    if len(records) < 2:
        return None

    side_files = []
    shapes = []
    slices = []

    for record in records:
        if record.role != FileRole.MODEL:
            side_files.append(record)
            continue

        parsed = pairing.parsed_of(record)
        if parsed is None or record.status != ImportStatus.DONE:
            return None

        if parsed.container in (FileContainer.GCODE, FileContainer.SLICED_3MF):
            if len(parsed.plates) == 1:
                slices.append(record)
        elif parsed.geometry is not None and len(parsed.plates) <= 1:
            shapes.append(record)

    if len(shapes) != 1:
        return None

    if len(slices) == 1:
        side_files.extend(slices)

    return (shapes[0], side_files) if side_files else None

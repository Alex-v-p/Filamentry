"""A drop seals arrivals independently of when the worker reads them."""

from collections.abc import Callable, Sequence
from typing import BinaryIO
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, InvalidInputError, Issue, NotFoundError
from filamentry.core.idempotency import fingerprint
from filamentry.core.jobs import request_cancel
from filamentry.core.quick_contracts import UndoRef
from filamentry.imports import automatic, gate, incoming_list, receiving, removal
from filamentry.imports.contracts import ImportStatus
from filamentry.imports.contracts_adding import Device
from filamentry.imports.drops.models import Drop, DropItem
from filamentry.imports.drops.schemas import DropOut, ReceivedFile, UploadOut, UploadReceipt
from filamentry.imports.models import ImportRecord
from filamentry.library import service as library


def checked_path(relative_path: str | None) -> str | None:
    if relative_path is None:
        return None

    parts = relative_path.split("/")

    if (
        any(part in {"", ".", ".."} for part in parts)
        or "\\" in relative_path
        or ":" in relative_path
        or not relative_path.isprintable()
    ):
        detail = "Use a path inside the selected folder."
        raise InvalidInputError(
            detail, issues=[Issue(code="relative_path", field="relative_path", message=detail)]
        )

    return relative_path


def receive_item(
    session: Session,
    stream: BinaryIO,
    found: receiving.LookedAt,
    drop_id: UUID,
    item_id: UUID,
    device: Device | None,
    relative_path: str | None,
    expected_count: int | None,
    *,
    proxy_refused_bytes: int | None = None,
) -> UploadOut:
    session.execute(
        insert(Drop).values(id=drop_id, expected_count=expected_count).on_conflict_do_nothing()
    )
    drop = _get(session, drop_id, lock=True)
    identity = fingerprint(
        {
            "name": found.name,
            "sha": found.sha256,
            "relative_path": relative_path,
            "device": device,
            "expected_count": expected_count,
            **({"proxy_refused_bytes": proxy_refused_bytes} if proxy_refused_bytes else {}),
        }
    )
    previous = session.get(DropItem, (drop_id, item_id))

    if previous is not None:
        # After a proxy refusal, an earlier committed receipt is still the answer.
        reports_same_file = (
            proxy_refused_bytes is not None
            and previous.file_name == found.name
            and previous.relative_path == relative_path
        )
        if previous.request_key != identity and not reports_same_file:
            raise ConflictError(
                "This item already has a receipt. Add the changed file in a new drop."
            )

        return UploadOut.model_validate(previous.receipt)

    if drop.finished:
        raise ConflictError("This drop is closed. Add the file in a new drop.")

    if expected_count is not None:
        if drop.expected_count is not None and drop.expected_count != expected_count:
            raise ConflictError("The number of files changed. Add new files in a new drop.")

        drop.expected_count = expected_count

    if drop.expected_count is not None and _item_count(session, drop_id) >= drop.expected_count:
        raise ConflictError("All files in this drop arrived. Add more files in a new drop.")

    if proxy_refused_bytes is None:
        result = receiving.receive(session, stream, found, drop_id, device, auto_file=True)
    else:
        refusal = gate.Refused(gate.RefusalCode.TOO_BIG, measured=proxy_refused_bytes)
        result = receiving.turn_down(session, found.name, drop_id, device, refusal)

    session.flush()
    row = incoming_list.row_of(session, result.id)
    record = session.get(ImportRecord, result.id)
    reason = None
    if record is None and row.reason_code:
        reason = gate.Refused(gate.RefusalCode(row.reason_code)).detail

        if row.reason_code == gate.RefusalCode.TOO_BIG and row.limit is not None:
            reason += f" The limit is {row.limit:,} bytes."

    receipt = UploadReceipt(
        stored=record is not None,
        file_id=record.model_file_id if record is not None else None,
        entry_id=record.model_id if record is not None else None,
        reason=reason,
    )
    answer = UploadOut(**row.model_dump(), **receipt.model_dump())

    session.add(
        DropItem(
            drop_id=drop_id,
            item_id=item_id,
            request_key=identity,
            receipt=answer.model_dump(mode="json"),
            file_name=found.name,
            relative_path=relative_path,
        )
    )
    return answer


def finish(
    session: Session, drop_id: UUID, item_ids: list[UUID], *, finish_received: bool = False
) -> DropOut:
    drop = _get(session, drop_id, lock=True)
    manifest = set(session.scalars(select(DropItem.item_id).where(DropItem.drop_id == drop_id)))

    if (
        manifest != set(item_ids)
        or len(manifest) != len(item_ids)
        or (
            not finish_received
            and drop.expected_count is not None
            and len(manifest) != drop.expected_count
        )
    ):
        raise ConflictError(
            "Some files in this selection have no receipt. Retry those files first."
        )

    if finish_received:
        drop.expected_count = len(manifest)
    drop.finished = True
    automatic.associate_drop(session, drop_id)

    return _summary(session, drop)


def summary(session: Session, drop_id: UUID) -> DropOut:
    return _summary(session, _get(session, drop_id))


def undo(
    session: Session,
    drop_id: UUID,
    basis: str,
    archive: Callable[[Sequence[UUID]], UUID | None],
) -> DropOut:
    drop = _get(session, drop_id, lock=True)

    if drop.undone:
        return _summary(session, drop)

    if not drop.finished or _basis(drop) != basis:
        raise ConflictError("The drop changed. Check the files again before undoing it.")

    records = list(
        session.scalars(
            select(ImportRecord)
            .where(ImportRecord.drop_id == drop_id, ImportRecord.automatic)
            .order_by(ImportRecord.id)
            .with_for_update()
        )
    )
    saved = session.scalar(
        select(func.count()).where(
            DropItem.drop_id == drop_id, DropItem.receipt["stored"].as_boolean().is_(True)
        )
    )
    if len(records) != saved:
        raise ConflictError("A file from this drop was removed. Its other files are still saved.")

    model_ids = sorted({row.model_id for row in records if row.model_id is not None})
    library.lock_models_of_prints(session, model_ids=model_ids)

    for record in records:
        model_id = record.model_id

        if (
            model_id is None
            or record.added_state != automatic.model_state(session, record)
            or removal.has_files_on_their_way(session, model_id)
        ):
            raise ConflictError(
                "A model in this drop has changed or is in use. Open it to review it.",
                code="changed_since_added",
            )

    event_id = archive(model_ids) if model_ids else None

    for record in records:
        record.gone_at = utc_now()

        if record.status in receiving.BEING_READ:
            record.status = ImportStatus.CANCELLED

            if record.job_id is not None:
                request_cancel(session, record.job_id)

    drop.undone = True
    return _summary(session, drop, event_id=event_id)


def _get(session: Session, drop_id: UUID, *, lock: bool = False) -> Drop:
    drop = session.get(Drop, drop_id, with_for_update=lock, populate_existing=lock)

    if drop is None:
        raise NotFoundError("This drop does not exist.")

    return drop


def _item_count(session: Session, drop_id: UUID) -> int:
    return session.scalar(select(func.count()).where(DropItem.drop_id == drop_id)) or 0


def _basis(drop: Drop) -> str:
    return fingerprint({"drop": drop.id, "finished": drop.finished, "undone": drop.undone})


def _summary(session: Session, drop: Drop, *, event_id: UUID | None = None) -> DropOut:
    session.flush()
    saved, refused = 0, 0

    stored_item = DropItem.receipt["stored"].as_boolean().label("stored_item")
    for stored, count in session.execute(
        select(stored_item, func.count()).where(DropItem.drop_id == drop.id).group_by("stored_item")
    ):
        if stored:
            saved = count
        else:
            refused = count

    review = session.scalar(
        select(func.count()).where(
            ImportRecord.drop_id == drop.id,
            ImportRecord.automatic,
            or_(
                ImportRecord.question.is_not(None),
                ImportRecord.reason_code == automatic.MODEL_CHANGED,
            ),
            ImportRecord.gone_at.is_(None),
        )
    )
    files = [
        ReceivedFile(
            item_id=row.item_id,
            name=row.file_name,
            **UploadReceipt.model_validate(row.receipt).model_dump(),
        )
        for row in session.scalars(
            select(DropItem)
            .where(DropItem.drop_id == drop.id)
            .order_by(DropItem.file_name, DropItem.item_id)
        )
    ]
    return DropOut(
        files=files,
        saved=saved,
        refused=refused,
        pending=(drop.expected_count or (saved + refused)) - saved - refused,
        review=review or 0,
        basis=_basis(drop),
        finished=drop.finished,
        undone=drop.undone,
        undo=(
            UndoRef(kind="batch", id=drop.id)
            if saved and drop.finished and not drop.undone
            else None
        ),
        event_id=event_id,
    )

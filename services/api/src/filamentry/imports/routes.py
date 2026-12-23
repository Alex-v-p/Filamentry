"""HTTP routes of the imports module. Thin: validation and calls to the service."""

from collections.abc import Callable
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, File, Form, UploadFile
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER, Actor
from filamentry.core.database import SessionDep
from filamentry.core.errors import DomainError, InvalidInputError, NotFoundError
from filamentry.core.idempotency import IdempotencyKey, change_once, hold_key, run_once
from filamentry.core.pagination import Limit, Offset, Page
from filamentry.core.settings import get_settings
from filamentry.imports import decisions, intake, manual, views, watched_missing, watched_preview
from filamentry.imports.contracts import (
    ChannelRequirement,
    ImportTarget,
    ImportTargetKind,
    NewPlate,
    PlateContent,
)
from filamentry.imports.linking import PartChoice, link_project
from filamentry.imports.models import ImportRecord, SlicerProject
from filamentry.imports.schemas import (
    AcceptPreviewIn,
    AcceptPreviewOut,
    BelongsToIn,
    ChannelIn,
    CreatedId,
    EstimateIn,
    EstimateOut,
    GroupModel,
    ImportOut,
    MissingFileOut,
    ModelPlatesOut,
    NewPlaceIn,
    PartChoiceIn,
    PartsAnswerIn,
    PlateContentsIn,
    PlateIn,
    PlateOut,
    PreviewOut,
    ProjectPartsIn,
    RejectedFileOut,
    RevisionAnswerIn,
    UploadOut,
    UploadResult,
    WatchedOut,
    WatchedPlaceOut,
)
from filamentry.imports.watched_states import file_name_of
from filamentry.library import service as library

router = APIRouter(prefix="/imports", tags=["imports"])

MAX_FILES_PER_UPLOAD = 30


@router.post("/uploads", status_code=201)
def upload_files(
    session: SessionDep,
    key: IdempotencyKey,
    files: Annotated[list[UploadFile], File()],
    target: Annotated[ImportTargetKind, Form()] = ImportTargetKind.NEW_MODEL,
    model_id: Annotated[UUID | None, Form()] = None,
    revision_id: Annotated[UUID | None, Form()] = None,
    new_model_name: Annotated[str | None, Form(max_length=200)] = None,
    keep_duplicates: Annotated[bool, Form()] = False,
) -> UploadOut:
    """Stores each file and queues its reading. One bad file does not stop the others."""
    if len(files) > MAX_FILES_PER_UPLOAD:
        raise InvalidInputError(f"Add at most {MAX_FILES_PER_UPLOAD} files at once.")

    # Storing large files takes a while; a look-up in that time must not close the key.
    hold_key(session, key)
    handed, rejected = _store(session, files)
    wanted = ImportTarget(target, model_id, revision_id, new_model_name)
    request = {
        "target": [target, model_id, revision_id, new_model_name, keep_duplicates],
        "files": [[file.name, file.stored.sha256] for file in handed],
    }

    def accept() -> UploadResult:
        records = intake.accept_files(
            session, OWNER, handed, wanted, keep_duplicates=keep_duplicates
        )

        return UploadResult(record_ids=[record.id for record in records])

    result = run_once(
        session,
        scope="imports.upload",
        key=key,
        request=request,
        result_type=UploadResult,
        operation=accept,
    )
    records = [session.get_one(ImportRecord, record_id) for record_id in result.record_ids]

    return UploadOut(
        batch_id=records[0].batch_id if records else None,
        records=[views.import_out(session, record) for record in records],
        rejected=rejected,
    )


def _store(
    session: Session, files: list[UploadFile]
) -> tuple[list[intake.HandedFile], list[RejectedFileOut]]:
    handed = []
    rejected = []

    for upload in files:
        name = intake.safe_name(upload.filename)

        try:
            stored = library.store_file(session, upload.file, get_settings().max_upload_bytes)
        except DomainError as error:
            rejected.append(RejectedFileOut(file_name=name, code=error.code, detail=error.detail))
        else:
            handed.append(intake.HandedFile(name, stored))

    return handed, rejected


@router.get("/records")
def list_imports(
    session: SessionDep, limit: Limit = 50, offset: Offset = 0, batch_id: UUID | None = None
) -> Page[ImportOut]:
    """Newest first."""
    conditions = [] if batch_id is None else [ImportRecord.batch_id == batch_id]
    total = session.scalar(select(func.count()).select_from(ImportRecord).where(*conditions))
    records = session.scalars(
        select(ImportRecord)
        .where(*conditions)
        .order_by(ImportRecord.id.desc())
        .limit(limit)
        .offset(offset)
    )

    return Page(
        items=[views.import_out(session, record) for record in records],
        total=total or 0,
        limit=limit,
        offset=offset,
    )


def _record_out(session: Session, record_id: UUID) -> ImportOut:
    session.flush()

    return views.import_out(session, decisions.load_record(session, record_id))


@router.get("/records/{record_id}")
def get_import(session: SessionDep, record_id: UUID) -> ImportOut:
    return views.import_out(session, decisions.load_record(session, record_id))


def _act_on_record(
    session: Session,
    key: str,
    record_id: UUID,
    name: str,
    action: Callable[[Session, Actor, ImportRecord], None],
) -> ImportOut:
    change_once(
        session,
        scope=f"imports.{name}:{record_id}",
        key=key,
        request={},
        operation=lambda: action(session, OWNER, decisions.load_record(session, record_id)),
    )

    return _record_out(session, record_id)


@router.post("/records/{record_id}/retry")
def retry_import(session: SessionDep, key: IdempotencyKey, record_id: UUID) -> ImportOut:
    return _act_on_record(session, key, record_id, "retry", intake.retry)


@router.post("/records/{record_id}/keep")
def keep_duplicate_import(session: SessionDep, key: IdempotencyKey, record_id: UUID) -> ImportOut:
    return _act_on_record(session, key, record_id, "keep_duplicate", intake.keep_duplicate)


@router.post("/records/{record_id}/cancel")
def cancel_duplicate_import(session: SessionDep, key: IdempotencyKey, record_id: UUID) -> ImportOut:
    return _act_on_record(session, key, record_id, "cancel_duplicate", intake.cancel_duplicate)


@router.post("/records/{record_id}/belongs-to")
def answer_belongs_to(
    session: SessionDep, key: IdempotencyKey, record_id: UUID, answer: BelongsToIn
) -> ImportOut:
    change_once(
        session,
        scope=f"imports.belongs_to:{record_id}",
        key=key,
        request=answer,
        operation=lambda: decisions.choose_owner_of_file(
            session,
            OWNER,
            record_id,
            answer.version,
            project_id=answer.project_id,
            model_id=answer.model_id,
            plate_id=answer.plate_id,
            new_model_name=answer.new_model_name,
        ),
    )

    return _record_out(session, record_id)


@router.post("/records/{record_id}/revision")
def answer_revision(
    session: SessionDep, key: IdempotencyKey, record_id: UUID, answer: RevisionAnswerIn
) -> ImportOut:
    change_once(
        session,
        scope=f"imports.revision:{record_id}",
        key=key,
        request=answer,
        operation=lambda: decisions.decide_revision(
            session,
            OWNER,
            record_id,
            answer.version,
            answer.action,
            part_ids=answer.part_ids,
            part_name=answer.part_name,
            existing_part_name=answer.existing_part_name,
        ),
    )

    return _record_out(session, record_id)


@router.post("/records/{record_id}/parts")
def answer_parts(
    session: SessionDep, key: IdempotencyKey, record_id: UUID, answer: PartsAnswerIn
) -> ImportOut:
    choices = _part_choices(answer.parts)
    change_once(
        session,
        scope=f"imports.parts:{record_id}",
        key=key,
        request=answer,
        operation=lambda: decisions.confirm_parts(
            session, OWNER, record_id, answer.version, choices, one_part=answer.one_part
        ),
    )

    return _record_out(session, record_id)


@router.get("/models/{model_id}/plates")
def list_model_plates(session: SessionDep, model_id: UUID) -> ModelPlatesOut:
    return views.model_plates(session, model_id)


def _part_choices(parts: list[PartChoiceIn]) -> list[PartChoice]:
    return [
        PartChoice(
            part.name,
            part.quantity,
            part.kind,
            tuple(part.object_keys),
            part.existing_part_id,
        )
        for part in parts
    ]


@router.put("/projects/{project_id}/parts", status_code=204)
def link_project_parts(
    session: SessionDep, key: IdempotencyKey, project_id: UUID, change: ProjectPartsIn
) -> None:
    """Links objects to parts after the import, for what is still unassigned."""
    project = session.get(SlicerProject, project_id)

    if project is None:
        raise NotFoundError("This project does not exist.")

    change_once(
        session,
        scope=f"imports.link_parts:{project_id}",
        key=key,
        request=change,
        operation=lambda: link_project(session, OWNER, project, _part_choices(change.parts)),
    )


def _channels(channels: list[ChannelIn]) -> tuple[ChannelRequirement, ...]:
    return tuple(ChannelRequirement(**channel.model_dump()) for channel in channels)


def _contents(plate: PlateIn | PlateContentsIn) -> tuple[PlateContent, ...]:
    return tuple(
        PlateContent(
            item.revision_id,
            item.copies,
            None if item.channels is None else tuple(item.channels),
        )
        for item in plate.contents
    )


@router.post("/plates", status_code=201)
def create_manual_plate(session: SessionDep, key: IdempotencyKey, plate: PlateIn) -> PlateOut:
    def create() -> CreatedId:
        new = NewPlate(
            model_id=plate.model_id,
            name=plate.name,
            contents=_contents(plate),
            channels=_channels(plate.channels),
            total_grams=plate.total_grams,
            duration_s=plate.duration_s,
            slicer_plate_id=plate.slicer_plate_id,
        )

        return CreatedId(id=manual.create_plate(session, OWNER, new))

    result = run_once(
        session,
        scope="imports.create_plate",
        key=key,
        request=plate,
        result_type=CreatedId,
        operation=create,
    )

    return views.one_plate(session, result.id)


@router.get("/plates/{plate_id}")
def get_plate(session: SessionDep, plate_id: UUID) -> PlateOut:
    manual.load_plate(session, plate_id)

    return views.one_plate(session, plate_id)


@router.put("/plates/{plate_id}/contents")
def replace_plate_contents(
    session: SessionDep, key: IdempotencyKey, plate_id: UUID, change: PlateContentsIn
) -> PlateOut:
    change_once(
        session,
        scope=f"imports.plate_contents:{plate_id}",
        key=key,
        request=change,
        operation=lambda: manual.set_plate_contents(
            session, OWNER, plate_id, change.version, _contents(change)
        ),
    )
    session.flush()

    return views.one_plate(session, plate_id)


@router.get("/plates/{plate_id}/estimates")
def list_estimates(
    session: SessionDep, plate_id: UUID, limit: Limit = 50, offset: Offset = 0
) -> Page[EstimateOut]:
    """Newest first, replaced ones included."""
    manual.load_plate(session, plate_id)
    estimates = views.estimates_of(session, plate_id)

    return Page(
        items=estimates[offset : offset + limit], total=len(estimates), limit=limit, offset=offset
    )


@router.post("/plates/{plate_id}/estimates", status_code=201)
def add_manual_estimate(
    session: SessionDep, plate_id: UUID, key: IdempotencyKey, estimate: EstimateIn
) -> PlateOut:
    def add() -> CreatedId:
        estimate_id = manual.set_manual_estimate(
            session,
            OWNER,
            plate_id,
            channels=_channels(estimate.channels),
            total_grams=estimate.total_grams,
            duration_s=estimate.duration_s,
        )

        return CreatedId(id=estimate_id)

    run_once(
        session,
        scope=f"imports.estimate:{plate_id}",
        key=key,
        request=estimate,
        result_type=CreatedId,
        operation=add,
    )

    return views.one_plate(session, plate_id)


@router.post("/estimates/{estimate_id}/accept")
def accept_estimate(session: SessionDep, key: IdempotencyKey, estimate_id: UUID) -> PlateOut:
    plate = run_once(
        session,
        scope=f"imports.accept_estimate:{estimate_id}",
        key=key,
        request={},
        result_type=CreatedId,
        operation=lambda: CreatedId(id=manual.accept_estimate(session, OWNER, estimate_id)),
    )
    session.flush()

    return views.one_plate(session, plate.id)


@router.get("/watched")
def get_watched_folder(session: SessionDep) -> WatchedOut:
    return views.watched_status(session)


@router.post("/watched/scan", status_code=202)
def scan_watched_folder(session: SessionDep, key: IdempotencyKey) -> WatchedOut:
    change_once(
        session,
        scope="imports.scan",
        key=key,
        request={},
        operation=lambda: watched_preview.request_scan(session),
    )

    return views.watched_status(session)


@router.get("/watched/preview")
def preview_watched_folder(session: SessionDep) -> PreviewOut:
    groups = watched_preview.proposed_groups(session)

    return PreviewOut(groups=[GroupModel.model_validate(group) for group in groups])


@router.post("/watched/preview/accept")
def accept_watched_preview(
    session: SessionDep, key: IdempotencyKey, choice: AcceptPreviewIn
) -> AcceptPreviewOut:
    groups = (
        None
        if choice.groups is None
        else [watched_preview.Group(g.name, tuple(g.paths)) for g in choice.groups]
    )

    return run_once(
        session,
        scope="imports.accept_preview",
        key=key,
        request=choice,
        result_type=AcceptPreviewOut,
        operation=lambda: AcceptPreviewOut(
            accepted_files=watched_preview.accept_preview(session, groups)
        ),
    )


@router.post("/watched/trust-root")
def trust_watched_folder(session: SessionDep, key: IdempotencyKey) -> WatchedOut:
    change_once(
        session,
        scope="imports.trust_folder",
        key=key,
        request={},
        operation=lambda: watched_preview.trust_root(session, OWNER),
    )
    session.flush()

    return views.watched_status(session)


@router.get("/watched/missing")
def list_missing_watched_files(
    session: SessionDep, limit: Limit = 50, offset: Offset = 0
) -> Page[MissingFileOut]:
    """The files that aren't in their place any more, newest first, with where they can be now."""
    rows, total = watched_missing.missing_files(session, limit=limit, offset=offset)
    places = watched_missing.new_places(session, rows)
    items = [
        MissingFileOut(
            id=row.id,
            path=row.path,
            file_name=file_name_of(row),
            model_id=row.model_id,
            missing_since=row.missing_since,
            places=[WatchedPlaceOut.model_validate(place) for place in places[row.id]],
        )
        for row in rows
        if row.missing_since is not None
    ]

    return Page(items=items, total=total, limit=limit, offset=offset)


@router.post("/watched/missing/{file_id}/use-place", status_code=204)
def use_new_watched_place(
    session: SessionDep, key: IdempotencyKey, file_id: UUID, choice: NewPlaceIn
) -> None:
    change_once(
        session,
        scope=f"imports.use_new_place:{file_id}",
        key=key,
        request=choice,
        operation=lambda: watched_missing.use_place(session, OWNER, file_id, choice.place_id),
    )


@router.post("/watched/missing/{file_id}/forget", status_code=204)
def forget_watched_file(session: SessionDep, key: IdempotencyKey, file_id: UUID) -> None:
    """Only stops looking: the model and its copy of the file stay."""
    change_once(
        session,
        scope=f"imports.forget_file:{file_id}",
        key=key,
        request={},
        operation=lambda: watched_missing.forget(session, OWNER, file_id),
    )

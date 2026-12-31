"""HTTP routes of the imports module. Thin: validation and calls to the service."""

from collections.abc import Callable, Sequence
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
from filamentry.core.text import VisibleName
from filamentry.imports import (
    decisions,
    figure_events,
    figure_routes,
    filament_names,
    intake,
    manual,
    routes_incoming,
    routes_model_drafts,
    routes_model_page,
    routes_plate_contents,
    service,
    views,
    watched_routes,
)
from filamentry.imports.contracts import (
    ChannelRequirement,
    FilamentChoice,
    ImportProgress,
    ImportTarget,
    ImportTargetKind,
    NewPlate,
    PlateContent,
)
from filamentry.imports.folders import routes as folder_routes
from filamentry.imports.linking import PartChoice, link_project
from filamentry.imports.models import ImportRecord, SlicerProject
from filamentry.imports.schemas import (
    BelongsToIn,
    ChannelIn,
    CreatedId,
    EstimateOut,
    FilamentNamesIn,
    ImportOut,
    ManualEstimateIn,
    ModelPlatesOut,
    PartChoiceIn,
    PartsAnswerIn,
    PlateContentsIn,
    PlateIn,
    PlateOut,
    ProjectPartsIn,
    RejectedFileOut,
    RevisionAnswerIn,
    UploadOut,
    UploadResult,
)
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
    new_model_name: Annotated[VisibleName | None, Form(max_length=200)] = None,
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


@router.get("/progress")
def get_progress(session: SessionDep) -> ImportProgress | None:
    """How far the files of the watched folder are that are being added. Null when none are."""
    return service.watched_progress(session)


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
        operation=lambda: _link_later(session, project, _part_choices(change.parts)),
    )


def _link_later(session: Session, project: SlicerProject, choices: list[PartChoice]) -> None:
    link_project(session, OWNER, project, choices)
    figure_events.follow_links(session, project.model_id)


def _channels(channels: Sequence[ChannelIn]) -> tuple[ChannelRequirement, ...]:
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
    session: SessionDep, plate_id: UUID, key: IdempotencyKey, estimate: ManualEstimateIn
) -> PlateOut:
    def add() -> CreatedId:
        estimate_id = manual.set_manual_estimate(
            session,
            OWNER,
            plate_id,
            channels=_channels(estimate.channels),
            total_grams=estimate.total_grams,
            duration_s=estimate.duration_s,
            not_used=estimate.not_used,
            for_filaments=(
                None
                if estimate.for_filaments is None
                else [FilamentChoice(**one.model_dump()) for one in estimate.for_filaments]
            ),
            grams_include_waste=estimate.grams_include_waste,
            patch=estimate.patch,
            supplied=estimate.model_fields_set,
            channel_fields={one.channel: one.model_fields_set for one in estimate.channels},
        )

        return CreatedId(id=estimate_id)

    run_once(
        session,
        scope=f"imports.estimate:{plate_id}",
        key=key,
        request=(
            estimate
            if estimate.patch is not None
            else estimate.model_dump(mode="json", exclude={"patch"})
        ),
        partial=bool(estimate.patch),
        result_type=CreatedId,
        operation=add,
    )

    return views.one_plate(session, plate_id)


@router.post("/plates/{plate_id}/filament-names")
def set_filament_names(
    session: SessionDep, plate_id: UUID, key: IdempotencyKey, names: FilamentNamesIn
) -> PlateOut:
    """ "Set colour" and "Set material": only the names change, the figures stay whose they are."""

    def name() -> CreatedId:
        channels = _channels(names.channels)

        return CreatedId(id=filament_names.set_filament_names(session, OWNER, plate_id, channels))

    run_once(
        session,
        scope=f"imports.filament_names:{plate_id}",
        key=key,
        request=names,
        result_type=CreatedId,
        operation=name,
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


router.include_router(routes_incoming.router)
router.include_router(routes_model_drafts.router)
router.include_router(folder_routes.router)
router.include_router(figure_routes.router)
router.include_router(routes_plate_contents.router)
router.include_router(watched_routes.router)
router.include_router(routes_model_page.router)

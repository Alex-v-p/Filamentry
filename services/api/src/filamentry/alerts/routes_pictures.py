"""Pictures of alerts: showing them, deleting them and how long they stay."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query
from fastapi.responses import FileResponse

from filamentry.alerts.contracts import not_built_yet
from filamentry.alerts.schemas import (
    KeepPictures,
    PictureKeepingPreview,
    PictureKeepingRequest,
    PictureKeepingView,
    PicturesDeleted,
)
from filamentry.auth.dependencies import OwnerDep
from filamentry.core.database import SessionDep
from filamentry.core.idempotency import IdempotencyKey, run_once

router = APIRouter()


@router.get("/picture-keeping")
def get_picture_keeping(session: SessionDep) -> PictureKeepingView:
    not_built_yet()


@router.put("/picture-keeping")
def set_picture_keeping(
    body: PictureKeepingRequest, session: SessionDep, actor: OwnerDep, key: IdempotencyKey
) -> PictureKeepingView:
    return run_once(
        session,
        scope="alerts.picture_keeping",
        key=key,
        request=body,
        result_type=PictureKeepingView,
        operation=not_built_yet,
    )


@router.get("/picture-keeping/preview")
def preview_picture_keeping(
    session: SessionDep, keep_pictures_s: Annotated[KeepPictures, Query()] = None
) -> PictureKeepingPreview:
    """What a shorter time would delete now. Changes nothing."""
    not_built_yet()


@router.get("/pictures/{picture_id}", response_class=FileResponse)
def get_alert_picture(picture_id: UUID, session: SessionDep) -> FileResponse:
    not_built_yet()


@router.post("/{alert_id}/pictures/delete")
def delete_alert_pictures(
    alert_id: UUID, session: SessionDep, actor: OwnerDep, key: IdempotencyKey
) -> PicturesDeleted:
    """For good. The alert, its times and its answer stay."""
    return run_once(
        session,
        scope=f"alerts.delete_pictures:{alert_id}",
        key=key,
        request={},
        result_type=PicturesDeleted,
        operation=not_built_yet,
    )

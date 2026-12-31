"""Pictures of alerts: showing them, deleting them and how long they stay."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from filamentry.alerts import inbox, pictures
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

# A drawing of the recording can hold scripts, so it may never run as part of the app.
_DRAWING_POLICY = "sandbox; default-src 'none'; style-src 'unsafe-inline'"


def _keeping(session: Session) -> PictureKeepingView:
    row = pictures.keeping(session)

    return PictureKeepingView(keep_pictures_s=row.keep_pictures_s, version=row.version)


@router.get("/picture-keeping")
def get_picture_keeping(session: SessionDep) -> PictureKeepingView:
    return _keeping(session)


@router.put("/picture-keeping")
def set_picture_keeping(
    body: PictureKeepingRequest, session: SessionDep, actor: OwnerDep, key: IdempotencyKey
) -> PictureKeepingView:
    def operation() -> PictureKeepingView:
        pictures.set_keeping(session, actor, keep_s=body.keep_pictures_s, version=body.version)

        return _keeping(session)

    return run_once(
        session,
        scope="alerts.picture_keeping",
        key=key,
        request=body,
        result_type=PictureKeepingView,
        operation=operation,
    )


@router.get("/picture-keeping/preview")
def preview_picture_keeping(
    session: SessionDep, keep_pictures_s: Annotated[KeepPictures, Query()] = None
) -> PictureKeepingPreview:
    """What a shorter time would delete now. Changes nothing."""
    found = pictures.would_go(session, keep_pictures_s)

    return PictureKeepingPreview(alerts=found.alerts, pictures=found.pictures)


@router.get("/pictures/{picture_id}", response_class=FileResponse)
def get_alert_picture(picture_id: UUID, session: SessionDep) -> FileResponse:
    path, media_type = pictures.file_of(session, picture_id)
    headers = {
        "X-Content-Type-Options": "nosniff",
        # Without this a browser may still show the picture after it was deleted, or after sign-out.
        "Cache-Control": "private, no-store",
    }

    if pictures.is_drawing(media_type):
        headers["Content-Security-Policy"] = _DRAWING_POLICY

    return FileResponse(path, media_type=media_type, headers=headers)


@router.post("/{alert_id}/pictures/delete")
def delete_alert_pictures(
    alert_id: UUID, session: SessionDep, actor: OwnerDep, key: IdempotencyKey
) -> PicturesDeleted:
    """For good. The alert, its times and its answer stay."""

    def operation() -> PicturesDeleted:
        deleted = pictures.delete_all(session, actor, inbox.lock_incident(session, alert_id))

        return PicturesDeleted(deleted=deleted.pictures, in_trial=deleted.in_trial)

    return run_once(
        session,
        scope=f"alerts.delete_pictures:{alert_id}",
        key=key,
        request={},
        result_type=PicturesDeleted,
        operation=operation,
    )

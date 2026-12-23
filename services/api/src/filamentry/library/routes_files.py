"""Routes that send files: originals as downloads, previews and thumbnails as pictures."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header
from fastapi.responses import FileResponse, Response

from filamentry.core.database import SessionDep
from filamentry.library.contracts import DerivativeKind
from filamentry.library.downloads import derived_file, original_download

router = APIRouter()

IfNoneMatch = Annotated[str | None, Header()]


@router.get("/files/{model_file_id}/download", response_class=FileResponse)
def download_file(session: SessionDep, model_file_id: UUID) -> FileResponse:
    return original_download(session, model_file_id)


@router.get("/files/{stored_file_id}/preview", response_class=Response)
def get_preview(
    session: SessionDep, stored_file_id: UUID, if_none_match: IfNoneMatch = None
) -> Response:
    return derived_file(session, stored_file_id, DerivativeKind.PREVIEW_MESH, if_none_match)


@router.get("/files/{stored_file_id}/thumbnail", response_class=Response)
def get_thumbnail(
    session: SessionDep, stored_file_id: UUID, if_none_match: IfNoneMatch = None
) -> Response:
    return derived_file(session, stored_file_id, DerivativeKind.THUMBNAIL, if_none_match)

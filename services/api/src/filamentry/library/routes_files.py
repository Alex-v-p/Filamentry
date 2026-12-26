"""Routes that send files: originals as downloads, previews and thumbnails as pictures."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Query
from fastapi.responses import FileResponse, Response, StreamingResponse

from filamentry.core.database import SessionDep
from filamentry.library.contracts import DerivativeKind
from filamentry.library.downloads import derived_file, files_as_zip, original_download

router = APIRouter()

IfNoneMatch = Annotated[str | None, Header()]


@router.get("/files/{model_file_id}/download", response_class=FileResponse)
def download_file(session: SessionDep, model_file_id: UUID) -> FileResponse:
    return original_download(session, model_file_id)


@router.get("/models/{model_id}/download", response_class=StreamingResponse)
def download_model_files(
    session: SessionDep, model_id: UUID, file_id: Annotated[list[UUID] | None, Query()] = None
) -> StreamingResponse:
    """The files of a model as one zip: all of them, or the chosen ones."""
    return files_as_zip(session, model_id, file_id)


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

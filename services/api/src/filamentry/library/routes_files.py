"""Routes that send files as downloads.

The 3D view and the thumbnail are in ``catalogue``, because ``imports`` can still have to make them.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query
from fastapi.responses import FileResponse, StreamingResponse

from filamentry.core.database import SessionDep
from filamentry.library.downloads import files_as_zip, original_download

router = APIRouter()


@router.get("/files/{model_file_id}/download", response_class=FileResponse)
def download_file(session: SessionDep, model_file_id: UUID) -> FileResponse:
    return original_download(session, model_file_id)


@router.get("/models/{model_id}/download", response_class=StreamingResponse)
def download_model_files(
    session: SessionDep, model_id: UUID, file_id: Annotated[list[UUID] | None, Query()] = None
) -> StreamingResponse:
    """The files of a model as one zip: all of them, or the chosen ones."""
    return files_as_zip(session, model_id, file_id)

"""The 3D view of a stored file. The library has the files, and ``imports`` can make them."""

from uuid import UUID

from fastapi.responses import Response
from sqlalchemy.orm import Session

from filamentry.imports import service as imports
from filamentry.imports.contracts import PreviewVersion
from filamentry.library import service as library


def preview(
    session: Session, stored_file_id: UUID, version: PreviewVersion, if_none_match: str | None
) -> Response:
    """Asking for a full version that isn't there yet has it made."""
    kind = imports.kind_to_serve(session, stored_file_id, version)

    if isinstance(kind, Response):
        return kind

    with imports.telling_since(session, stored_file_id):
        return library.derived_file(session, stored_file_id, kind, if_none_match)

"""The 3D view and the thumbnail of a stored file. The library has them; ``imports`` makes them."""

from uuid import UUID

from fastapi.responses import Response
from sqlalchemy.orm import Session

from filamentry.imports import service as imports
from filamentry.imports.contracts import PreviewVersion
from filamentry.library import service as library
from filamentry.library.contracts import DerivativeKind


def preview(
    session: Session, stored_file_id: UUID, version: PreviewVersion, if_none_match: str | None
) -> Response:
    """Asking for a full version that isn't there yet has it made."""
    kind = imports.kind_to_serve(session, stored_file_id, version)

    if isinstance(kind, Response):
        return kind

    with imports.telling_since(session, stored_file_id):
        return _derived(session, stored_file_id, kind, if_none_match)


def thumbnail(session: Session, stored_file_id: UUID, if_none_match: str | None) -> Response:
    return _derived(session, stored_file_id, DerivativeKind.THUMBNAIL, if_none_match)


def _derived(
    session: Session, stored_file_id: UUID, kind: DerivativeKind, if_none_match: str | None
) -> Response:
    return library.derived_file(
        session,
        stored_file_id,
        kind,
        if_none_match,
        is_awaited=imports.awaits_pictures(session, stored_file_id),
    )

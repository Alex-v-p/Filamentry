"""Sending stored files to the browser without ever letting them run there."""

import unicodedata
from collections.abc import Collection
from pathlib import PurePosixPath
from urllib.parse import quote
from uuid import UUID

from fastapi.responses import FileResponse, Response, StreamingResponse
from sqlalchemy.orm import Session

from filamentry.core.errors import NotFoundError
from filamentry.library import storage
from filamentry.library.contracts import DerivativeKind
from filamentry.library.files import (
    file_facts,
    get_derivative,
    get_stored_file,
    is_previewable,
    stored_file_path,
)
from filamentry.library.records import get_model_file

MAX_FILE_NAME = 180
# Even if a browser were to show an attached file, it could run no script and load nothing.
SAFE_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "sandbox; default-src 'none'",
}


def safe_file_name(name: str) -> str:
    """No control characters or path separators, and short enough, with the extension kept."""
    cleaned = "".join(
        "_" if character in '"\\/' else character
        for character in name
        if unicodedata.category(character)[0] != "C"
    ).strip(" .")

    if not cleaned:
        return "download"

    if len(cleaned) <= MAX_FILE_NAME:
        return cleaned

    suffix = PurePosixPath(cleaned).suffix[:20]

    return cleaned[: MAX_FILE_NAME - len(suffix)] + suffix


def content_disposition(name: str) -> str:
    """RFC 6266: a plain ASCII name for old clients and the exact one, encoded."""
    name = safe_file_name(name)
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "replace").decode()

    return f"attachment; filename=\"{plain}\"; filename*=UTF-8''{quote(name, safe='')}"


def original_download(session: Session, model_file_id: UUID) -> FileResponse:
    reference = get_model_file(session, model_file_id)
    path = stored_file_path(session, reference.stored_file_id)

    if not path.is_file():
        raise NotFoundError("The stored file is not on disk. Restore it from a backup.")

    headers = {
        **SAFE_HEADERS,
        "Content-Disposition": content_disposition(reference.display_name),
    }

    return FileResponse(path, media_type="application/octet-stream", headers=headers)


def files_as_zip(
    session: Session, model_id: UUID, model_file_ids: Collection[UUID] | None
) -> StreamingResponse:
    raise NotImplementedError


def derived_file(
    session: Session, stored_file_id: UUID, kind: DerivativeKind, if_none_match: str | None
) -> Response:
    """A preview or thumbnail, or a 404 that says whether it can still appear."""
    stored = get_stored_file(session, stored_file_id)
    derivative = get_derivative(session, stored.id, kind)

    if derivative is not None:
        path = storage.derived_path(derivative.path)

        if path.is_file():
            etag = f'"{stored.sha256[:16]}-{int(derivative.updated_at.timestamp() * 1000)}"'
            headers = {**SAFE_HEADERS, "ETag": etag, "Cache-Control": "private, no-cache"}

            if if_none_match == etag:
                return Response(status_code=304, headers=headers)

            return FileResponse(path, media_type=derivative.media_type, headers=headers)

    facts = file_facts(session, [stored.id]).get(stored.id)

    if facts is not None and facts.problem is not None:
        raise NotFoundError("No preview could be made of this file.", code="preview_failed")

    if not is_previewable(session, stored.id):
        raise NotFoundError("This kind of file has no preview.")

    raise NotFoundError("The preview is not ready yet.", code="preview_not_ready")

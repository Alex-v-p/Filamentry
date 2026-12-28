"""The photo of a print: one per print, JPG, PNG or HEIC, up to 25 MB (D6, "Result form", field 9).

A photo is uploaded when it is chosen and attached when the form is saved. Until then it is loose:
no record holds its bytes, and it is forgotten when the form is discarded or after a day.
"""

from datetime import timedelta
from io import BytesIO
from typing import BinaryIO
from uuid import UUID

from sqlalchemy import delete
from sqlalchemy.orm import Session

from filamentry.core.clock import utc_now
from filamentry.core.errors import InvalidInputError, PayloadTooLargeError
from filamentry.core.heic import HEIC_HEADER_BYTES, HEIC_MEDIA_TYPE, is_heic
from filamentry.library import service as library
from filamentry.printer import kept_pictures
from filamentry.printer.config import get_printer_settings
from filamentry.printer.models import Attempt, LoosePhoto
from filamentry.printer.saved_form import Photo

# The name under which the library keeps photos of prints, so they never count as unused.
PHOTO_HOLDER = "attempt_photo"

# The content decides, never the name: an iPhone photo can be a HEIC file called .jpg.
_SIGNATURES = {b"\xff\xd8\xff": "image/jpeg", b"\x89PNG\r\n\x1a\n": "image/png"}

_KEPT_LOOSE = timedelta(days=1)


def store_photo(session: Session, stream: BinaryIO) -> Photo:
    max_bytes = get_printer_settings().max_photo_bytes
    limit = f"{max_bytes // (1024 * 1024)} MB"
    size = stream.seek(0, 2)

    if size > max_bytes:
        raise PayloadTooLargeError(
            f"This photo is {-(-size // (1024 * 1024))} MB. The limit is {limit}.",
            code="photo_too_large",
        )

    stream.seek(0)
    head = stream.read(HEIC_HEADER_BYTES)
    stream.seek(0)
    media_type = next((kind for start, kind in _SIGNATURES.items() if head.startswith(start)), None)

    if is_heic(head):
        media_type = HEIC_MEDIA_TYPE

    if media_type is None:
        raise InvalidInputError(
            f"This photo can't be read. Use a JPG, PNG or HEIC up to {limit}.",
            code="photo_not_readable",
        )

    return Photo(library.store_file(session, stream, max_bytes).id, media_type)


def attach_photo(session: Session, attempt: Attempt, photo: Photo) -> bool:
    """False: the print has this photo already."""
    if attempt.photo_file_id == photo.file_id:
        return False

    attempt.photo_file_id = photo.file_id
    attempt.photo_media_type = photo.media_type
    library.hold_file(session, photo.file_id, PHOTO_HOLDER, attempt.id)

    return True


def from_camera(session: Session, attempt: Attempt | None) -> Photo:
    """ "Use the camera picture": a copy of the last one that was kept of this print."""
    kept = None if attempt is None else kept_pictures.picture_of(attempt)

    if kept is None:
        raise InvalidInputError("No camera picture of this print.", code="no_camera_picture")

    max_bytes = get_printer_settings().max_photo_bytes

    return Photo(library.store_file(session, BytesIO(kept.data), max_bytes).id, kept.media_type)


# --- Not saved with a print yet -------------------------------------------------------------------


def keep_loose(session: Session, stream: BinaryIO) -> UUID:
    session.execute(delete(LoosePhoto).where(LoosePhoto.created_at < utc_now() - _KEPT_LOOSE))
    stored = store_photo(session, stream)
    loose = LoosePhoto(file_id=stored.file_id, media_type=stored.media_type)
    session.add(loose)
    session.flush()

    return loose.id


def take_loose(session: Session, photo_id: UUID) -> Photo:
    """For the form that is saved now. It stays there for a preview or a repeat."""
    loose = session.get(LoosePhoto, photo_id)

    if loose is None:
        raise InvalidInputError(
            "This photo isn't there any more. Choose it again.", code="photo_gone"
        )

    return Photo(loose.file_id, loose.media_type)


def discard_loose(session: Session, photo_id: UUID) -> None:
    session.execute(delete(LoosePhoto).where(LoosePhoto.id == photo_id))

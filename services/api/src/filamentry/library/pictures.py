"""A photo of a model on the page, large or small (D2, "Files, uploads and links").

The original only ever goes out as a download. What a page shows is drawn anew from its pixels, so
nothing else that stands in the file reaches the browser, such as the place where it was taken.
"""

import io
import warnings
from threading import BoundedSemaphore
from uuid import UUID

from fastapi.responses import Response
from PIL import Image, ImageOps

from filamentry.core.database import unit_of_work
from filamentry.core.errors import NotFoundError
from filamentry.core.heic import HEIC_HEADER_BYTES, is_heic
from filamentry.core.settings import get_settings
from filamentry.imports.parsing.reader import photo_preview
from filamentry.library.downloads import SAFE_HEADERS
from filamentry.library.files import get_stored_file, stored_file_path
from filamentry.library.records import get_model_file

# An SVG can hold active content. HEIC is decoded in the limited reader.
_READABLE = ("JPEG", "PNG", "WEBP")

_LARGE_SIDE = 2400
_SMALL_SIDE = 480
# What a phone makes at most in daily use: "50 megapixels" is up to 8192 x 6144. A small file can
# claim to be far larger than memory.
_MOST_PIXELS = 51_000_000
# A page asks for several at once, and each can take hundreds of megabytes while it is drawn.
_DRAWING = BoundedSemaphore(2)
# These can be made smaller as they are. A palette, for example, has no colours in between.
_CAN_SHRINK = {"RGB", "RGBA", "L", "LA", "CMYK", "YCbCr"}


def picture(model_file_id: UUID, *, small: bool, if_none_match: str | None) -> Response:
    with unit_of_work() as session:
        reference = get_model_file(session, model_file_id)
        stored = get_stored_file(session, reference.stored_file_id)
        etag = f'"{stored.sha256[:16]}-{"small" if small else "large"}"'
        path = stored_file_path(session, stored.id)

    headers = {**SAFE_HEADERS, "ETag": etag, "Cache-Control": "private, no-cache"}

    if if_none_match == etag:
        return Response(status_code=304, headers=headers)

    if not path.is_file():
        raise NotFoundError("The stored file is not on disk. Restore it from a backup.")

    longest_side = _SMALL_SIDE if small else _LARGE_SIDE

    with path.open("rb") as source:
        heic = is_heic(source.read(HEIC_HEADER_BYTES))

    if heic:
        preview = photo_preview(
            path,
            longest_side=longest_side,
            max_pixels=_MOST_PIXELS,
            max_bytes=get_settings().max_upload_bytes,
        )

        if preview is None:
            raise _no_picture()

        data, media_type = preview
        return Response(data, media_type=media_type, headers=headers)

    try:
        with warnings.catch_warnings():
            # The limit below decides, not the warning of the library.
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)

            with Image.open(path, formats=_READABLE) as image:
                if image.width * image.height > _MOST_PIXELS:
                    raise _no_picture()

                with _DRAWING:
                    data = _drawn_anew(image, longest_side)
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as error:
        raise _no_picture() from error

    return Response(data, media_type="image/webp", headers=headers)


def _no_picture() -> NotFoundError:
    return NotFoundError("This file can't be shown as a picture.", code="no_picture")


def _drawn_anew(image: Image.Image, longest_side: int) -> bytes:
    has_alpha = "A" in image.getbands() or "transparency" in image.info
    mode = "RGBA" if has_alpha else "RGB"
    # Smaller first, so that every further copy is small too. A JPEG is even read smaller.
    can_shrink = image.mode in _CAN_SHRINK and "transparency" not in image.info
    small = image if can_shrink else image.convert(mode)
    small.thumbnail((longest_side, longest_side))
    # A camera stores a photo sideways and says how to turn it; that note is left out below.
    pixels = ImageOps.exif_transpose(small).convert(mode)
    clean = Image.new(pixels.mode, pixels.size)
    clean.paste(pixels)
    target = io.BytesIO()
    clean.save(target, "WEBP", quality=85)

    return target.getvalue()

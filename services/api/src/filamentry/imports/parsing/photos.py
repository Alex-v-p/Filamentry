"""A copy of a photo made in the limited reader process."""

import warnings
from importlib import import_module
from pathlib import Path

from PIL import Image, ImageOps

from filamentry.imports.parsing.thumbnail import SIZE

# A phone makes photos of 50 million pixels.
MAX_PIXELS = 120_000_000


def save_small_copy(
    path: Path, target: Path, *, longest_side: int = SIZE, max_pixels: int = MAX_PIXELS
) -> bool:
    """Re-encode a photo. False when it is not usable or the decoder is unavailable."""
    heic = target.suffix == ".jpg"
    formats = ("HEIF",) if heic else ("PNG", "JPEG", "WEBP")

    try:
        if heic:
            decoder = import_module("pillow_heif")
            decoder.register_heif_opener(
                thumbnails=False, depth_images=False, aux_images=False, decode_threads=1
            )

        with warnings.catch_warnings():
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)

            with Image.open(path, formats=formats) as source:
                # The size comes from the header, so this is checked before any pixel is decoded.
                if source.width * source.height > max_pixels:
                    return False

                # Reads a large photo at a smaller size at once.
                source.draft("RGB", (longest_side * 2, longest_side * 2))
                picture = source.convert("RGB" if heic else "RGBA")

        picture.thumbnail((longest_side, longest_side))

        if heic:
            ImageOps.exif_transpose(picture, in_place=True)

        clean = Image.new(picture.mode, picture.size)
        clean.paste(picture)
        clean.save(target, "JPEG" if heic else "WEBP", quality=85)
    except (ImportError, OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return False

    return True

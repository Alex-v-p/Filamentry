"""A small copy of a photo that goes along with a model, made in the limited reader process."""

import warnings
from pathlib import Path

from PIL import Image

from filamentry.imports.parsing.thumbnail import SIZE

# A phone makes photos of 50 million pixels.
MAX_PIXELS = 120_000_000


def save_small_copy(path: Path, target: Path) -> bool:
    """Re-encodes a PNG, JPG or WebP. False when it is not a usable picture."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)

            with Image.open(path, formats=("PNG", "JPEG", "WEBP")) as source:
                # The size comes from the header, so this is checked before any pixel is decoded.
                if source.width * source.height > MAX_PIXELS:
                    return False

                # Reads a large photo at a smaller size at once.
                source.draft("RGB", (SIZE * 2, SIZE * 2))
                picture = source.convert("RGBA")

        picture.thumbnail((SIZE, SIZE))
        picture.save(target, "WEBP", quality=85)
    except OSError, ValueError, SyntaxError, Image.DecompressionBombError:
        return False

    return True

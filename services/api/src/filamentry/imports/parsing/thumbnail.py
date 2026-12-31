"""Thumbnails: the slicer's picture re-encoded, or a simple shaded view of the preview mesh."""

import io
import warnings
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from filamentry.imports.parsing.preview import PreviewNode

SIZE = 512
MAX_SOURCE_BYTES = 32 * 1024 * 1024

# Drawn larger and scaled down, which smooths the edges.
_CANVAS = SIZE * 2
_MARGIN = 0.06
_BASE_COLOUR = np.array([168.0, 176.0, 188.0])
_LIGHT = np.array([-0.35, 0.55, 0.76])


def save_embedded(data: bytes, max_pixels: int, target: Path) -> bool:
    """Re-encodes a PNG or JPEG from inside a file. False when it is not a usable picture."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)

            with Image.open(io.BytesIO(data), formats=("PNG", "JPEG")) as source:
                # The size comes from the header, so this is checked before any pixel is decoded.
                if source.width * source.height > max_pixels:
                    return False

                picture = source.convert("RGBA")

        picture.thumbnail((SIZE, SIZE))
        picture.save(target, "WEBP", quality=85)
    except OSError, ValueError, SyntaxError, Image.DecompressionBombError:
        return False

    return True


def _view_matrix() -> np.ndarray:
    """Looks at a Z-up model from the front right, slightly above: screen right, up, towards."""
    turn = np.radians(35)
    tilt = np.radians(28)

    right = np.array([np.cos(turn), np.sin(turn), 0.0])
    forward = np.array([-np.sin(turn), np.cos(turn), 0.0])
    up = np.array([0.0, 0.0, 1.0])

    screen_up = up * np.cos(tilt) + forward * np.sin(tilt)
    towards = up * np.sin(tilt) - forward * np.cos(tilt)

    return np.stack([right, screen_up, towards])


def render(nodes: list[PreviewNode], target: Path) -> None:
    """Paints the triangles back to front on a transparent background."""
    view = _view_matrix()
    corners = np.concatenate([node.vertices[node.triangles] for node in nodes]) @ view.T

    lower = corners[..., :2].min(axis=(0, 1))
    upper = corners[..., :2].max(axis=(0, 1))
    scale = _CANVAS * (1 - 2 * _MARGIN) / max(float((upper - lower).max()), 1e-9)

    screen = (corners[..., :2] - (lower + upper) / 2) * scale
    screen[..., 1] *= -1  # images count downwards
    screen += _CANVAS / 2

    normals = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    lengths = np.linalg.norm(normals, axis=1)
    normals /= np.where(lengths, lengths, 1)[:, None]
    # Both sides are lit alike, so inconsistent winding in a file leaves no black patches.
    light = 0.35 + 0.65 * np.abs(normals @ (_LIGHT / np.linalg.norm(_LIGHT)))
    colours = (light[:, None] * _BASE_COLOUR).clip(0, 255).astype(np.uint8)

    order = np.argsort(corners[..., 2].mean(axis=1), kind="stable")
    picture = Image.new("RGBA", (_CANVAS, _CANVAS), (0, 0, 0, 0))
    draw = ImageDraw.Draw(picture)

    for points, colour in zip(screen[order].tolist(), colours[order].tolist(), strict=True):
        draw.polygon([tuple(point) for point in points], fill=(*colour, 255))

    picture.resize((SIZE, SIZE), Image.Resampling.LANCZOS).save(target, "WEBP", quality=85)

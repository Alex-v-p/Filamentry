"""STL files, binary and ASCII. STL names no unit and no parts."""

from array import array
from pathlib import Path

import numpy as np

from filamentry.imports.parsing.scene import (
    BLOCK_TRIANGLES,
    Mesh,
    TooComplex,
    build_mesh,
    damaged_mesh,
)
from filamentry.imports.parsing.types import ParseLimits, ParseRefused

HEADER_BYTES = 84
_TRIANGLE = np.dtype([("normal", "<f4", 3), ("corners", "<f4", (3, 3)), ("extra", "<u2")])
_MAX_LINE_BYTES = 4096


def binary_triangle_count(head: bytes) -> int:
    return int.from_bytes(head[80:HEADER_BYTES], "little")


def binary_size(triangle_count: int) -> int:
    return HEADER_BYTES + triangle_count * _TRIANGLE.itemsize


def incomplete() -> ParseRefused:
    return ParseRefused("incomplete_stl", "The STL file is incomplete. Try exporting it again.")


def looks_ascii(head: bytes) -> bool:
    text = head.lstrip()

    return text.startswith(b"solid") and b"\0" not in head and (b"facet" in head or b"end" in head)


def _unwelded(coordinates: np.ndarray) -> Mesh:
    return build_mesh(coordinates, np.arange(len(coordinates) // 3, dtype=np.int32))


def read_binary(path: Path, triangle_count: int, limits: ParseLimits) -> Mesh:
    """The caller has checked that the file holds ``triangle_count`` triangles."""
    if triangle_count > limits.max_unique_triangles:
        raise TooComplex

    # Kept as the float32 the file holds, and read in blocks: large files have to fit in memory.
    corners = np.empty((triangle_count, 3, 3), dtype="<f4")

    with path.open("rb") as source:
        source.seek(HEADER_BYTES)

        for start in range(0, triangle_count, BLOCK_TRIANGLES):
            count = min(BLOCK_TRIANGLES, triangle_count - start)
            records = np.fromfile(source, dtype=_TRIANGLE, count=count)
            corners[start : start + count] = records["corners"]

    return _unwelded(corners.reshape(-1))


def read_ascii(path: Path, limits: ParseLimits) -> Mesh:
    coordinates = array("f")
    ended = False

    with path.open("rb") as source:
        while line := source.readline(_MAX_LINE_BYTES):
            words = line.split()

            if not words:
                continue

            if words[0] == b"vertex":
                if len(words) != 4:
                    raise damaged_mesh()

                try:
                    coordinates.extend((float(words[1]), float(words[2]), float(words[3])))
                except ValueError:
                    raise damaged_mesh() from None

                if len(coordinates) > 9 * limits.max_unique_triangles:
                    raise TooComplex

            ended = words[0] == b"endsolid"

    if not ended:
        raise incomplete()

    if len(coordinates) % 9:
        raise damaged_mesh()

    return _unwelded(np.frombuffer(coordinates, dtype=np.float32))

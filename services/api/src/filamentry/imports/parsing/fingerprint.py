"""A hash of one object's shape, for telling whether a re-export changed it.

It is computed from the object's own meshes and the component transforms inside it, never from
plate coordinates: the build item only contributes its scaling and mirroring. So every copy of an
object, wherever it stands and however it is turned on the plate, has the same value. Names,
settings, triangle order and how corners are shared do not count either.

Corners are compared to 0.001 mm, measured from the object's own lower corner. Limits: turning the
mesh itself (not the placement) changes the value; so does re-meshing the same design; and after a
mesh has been moved inside its file, a corner lying exactly between two steps can round the other
way. So equal means the same triangles, and unequal is only a reason to ask.
"""

import hashlib

import numpy as np
from numpy.typing import NDArray

from filamentry.imports.parsing.scene import (
    BLOCK_TRIANGLES,
    Matrix,
    Mesh,
    Points,
    corner_blocks,
)

_QUANTUM_MM = 0.001
# STL names no unit and is read as millimetres.
_MM_PER_UNIT = {"um": 0.001, "mm": 1.0, "cm": 10.0, "inch": 25.4, "ft": 304.8, "m": 1000.0}
# Scale factors are compared to 0.01 %, above the noise of a written rotation matrix.
_SCALE_DECIMALS = 4

Hashes = NDArray[np.uint64]


def mm_per_unit(unit: str) -> float:
    return _MM_PER_UNIT[unit]


def stretch_of(placement: Matrix) -> tuple[Matrix, bool]:
    """The build item's scaling without its rotation, and whether it mirrors."""
    linear = placement[:3, :3]
    values, vectors = np.linalg.eigh(linear @ linear.T)
    stretch = (vectors * np.sqrt(np.clip(values, 0, None))) @ vectors.T
    mirrored = bool(np.linalg.det(linear) < 0)

    matrix = np.eye(4)
    matrix[:3, :3] = stretch.round(_SCALE_DECIMALS)

    if mirrored:
        # Which axis was mirrored is only a matter of rotation, so one fixed mirror stands for all.
        matrix[:, 0] *= -1

    return matrix, mirrored


def _mix(values: Hashes) -> Hashes:
    """The splitmix64 finaliser: spreads every bit of a number over the whole result."""
    values = (values ^ (values >> np.uint64(30))) * np.uint64(0xBF58476D1CE4E5B9)
    values = (values ^ (values >> np.uint64(27))) * np.uint64(0x94D049BB133111EB)

    mixed: Hashes = values ^ (values >> np.uint64(31))

    return mixed


def _triangle_hashes(corners: Points, lower: Points, mirrored: bool) -> Hashes:
    with np.errstate(over="ignore", invalid="ignore"):
        steps = np.rint((corners - lower) / _QUANTUM_MM).astype(np.int64).view(np.uint64)

    points = _mix(_mix(_mix(steps[..., 0]) + steps[..., 1]) + steps[..., 2])
    total = np.zeros(len(points), dtype=np.uint64)

    # A mirrored copy is read the other way round, so that its triangles still face outwards.
    if mirrored:
        points = points[:, ::-1]

    # The same whichever corner comes first, but not when the triangle faces the other way.
    for first, second in ((0, 1), (1, 2), (2, 0)):
        total += _mix(points[:, first] * np.uint64(0x9E3779B97F4A7C15) + points[:, second])

    return total


def scale_of(placement: Matrix) -> tuple[float, float, float]:
    """The factor along each of the object's own axes. Rotating and mirroring don't count."""
    x, y, z = np.linalg.norm(placement[:3, :3], axis=1)

    return float(x), float(y), float(z)


def side_down(placement: Matrix) -> tuple[float, float, float]:
    """The direction in the object's own axes that points down on the plate.

    Turning around the upright axis gives the same direction.
    """
    lengths = np.linalg.norm(placement[:3, :3], axis=1)
    x, y, z = -placement[:3, 2] / np.where(lengths == 0, 1, lengths)

    return float(x), float(y), float(z)


def paint_fingerprint(painted: list[tuple[Mesh, NDArray[np.int32], Hashes]]) -> str | None:
    """A hash of the painted triangles, each where it is on its own mesh. None: nothing is painted.

    The placement and the scale don't matter, nor the order of the triangles.
    """
    hashes = []

    for mesh, triangles, strokes in painted:
        lower = mesh.vertices.min(axis=0)

        for start in range(0, len(triangles), BLOCK_TRIANGLES):
            chosen = triangles[start : start + BLOCK_TRIANGLES]
            corners = mesh.vertices[mesh.triangles[chosen]]
            places = _triangle_hashes(corners, lower, mirrored=False)
            hashes.append(_mix(places + _mix(strokes[start : start + BLOCK_TRIANGLES])))

    if not hashes:
        return None

    together = np.concatenate(hashes)
    together.sort()

    return hashlib.sha256(together).hexdigest()


def shape_fingerprint(
    parts: list[tuple[Mesh, Matrix]],
    placement: Matrix,
    unit: str | None,
    *,
    with_scale: bool = True,
) -> str:
    """``parts`` are the object's meshes, each with its transform relative to the build item.

    ``with_scale`` False: as if it was placed at 100 %, so only a mirrored one is another shape.
    """
    stretch, mirrored = stretch_of(placement)

    if not with_scale:
        stretch = np.diag([-1.0 if mirrored else 1.0, 1.0, 1.0, 1.0])

    to_millimetres = np.eye(4) * _MM_PER_UNIT.get(unit or "mm", 1.0)
    to_millimetres[3, 3] = 1
    placed = [(mesh, local @ stretch @ to_millimetres) for mesh, local in parts]

    lows = [
        corners.min(axis=(0, 1))
        for mesh, matrix in placed
        for corners in corner_blocks(mesh, matrix)
    ]
    lower = np.stack(lows).min(axis=0)

    hashes = np.empty(sum(len(mesh.triangles) for mesh, _ in placed), dtype=np.uint64)
    filled = 0

    for mesh, matrix in placed:
        for corners in corner_blocks(mesh, matrix):
            hashes[filled : filled + len(corners)] = _triangle_hashes(corners, lower, mirrored)
            filled += len(corners)

    hashes.sort()

    return hashlib.sha256(hashes).hexdigest()

"""Whether two shapes are the same, mirrored, close or different (D3, "Identical").

A fingerprint also changes when a mesh is turned or divided in another way. This compares the
points: the same shape has every point within 0.001 mm, in any position and turned any way. It runs
in the limited reader process, because the files are untrusted. Whatever takes too long, is too
large or has too many equal corners is "not compared", never "the same".
"""

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from filamentry.imports.contracts_adding import ShapeMatch
from filamentry.imports.parsing.archive import Archive
from filamentry.imports.parsing.fingerprint import _MM_PER_UNIT
from filamentry.imports.parsing.geometry import measure_groups
from filamentry.imports.parsing.scene import Instance, TooComplex, corner_blocks
from filamentry.imports.parsing.stl import (
    HEADER_BYTES,
    binary_size,
    binary_triangle_count,
    looks_ascii,
    read_ascii,
    read_binary,
)
from filamentry.imports.parsing.threemf import read_3mf
from filamentry.imports.parsing.types import ParseLimits

Vectors = NDArray[np.float64]

TOLERANCE_MM = 0.001
CLOSE_SIZE_MM = 0.1
CLOSE_VOLUME = 0.01
SAME_VOLUME = 0.0005

# Two shapes of this many triangles are compared in a few seconds.
MAX_TRIANGLES = 1_000_000
# A round shape fits in many positions; after this many tries nobody can tell.
_MAX_POSITIONS = 3_000
# Corners nearer than this are one point: programs round each triangle on its own.
_WELD_MM = 0.0001
# A first position comes from three points, so it is a little off until all points refine it.
_ROUGH_MM = 0.02
_SAMPLE = 200
# An STL names no unit, and the owner can have said another one than mm (E23).
_UNITS_OF_STL = ("mm", "inch", "cm", "m")


@dataclass(frozen=True)
class Solid:
    points: Vectors  # every corner once, around their middle
    size: Vectors  # the sides of the box around it, as it lies in the file
    volume: float


def load_shape(path: Path, fingerprint: str, limits: ParseLimits) -> Solid | None:
    """The object with this fingerprint. None: it isn't in the file, or it is too large."""
    try:
        instances, unit = _instances(path, limits)
    except TooComplex, MemoryError:
        return None

    for one_unit in (unit,) if unit else _UNITS_OF_STL:
        for number, group in measure_groups(instances, one_unit).items():
            if group.fingerprint != fingerprint:
                continue

            if group.triangle_count > MAX_TRIANGLES:
                return None

            members = [one for one in instances if one.group == number]

            return solid_of(members, _MM_PER_UNIT.get(one_unit, 1.0))

    return None


def _instances(path: Path, limits: ParseLimits) -> tuple[list[Instance], str | None]:
    with path.open("rb") as source:
        head = source.read(4096)

    if head.startswith(b"PK"):
        archive = Archive(path, limits)

        try:
            content = read_3mf(archive, limits, path.name)
        finally:
            archive.close()

        geometry = content.parsed.geometry

        return content.instances, geometry.unit if geometry else None

    count = binary_triangle_count(head) if len(head) >= HEADER_BYTES else 0
    is_ascii = looks_ascii(head) and path.stat().st_size != binary_size(count)
    mesh = read_ascii(path, limits) if is_ascii else read_binary(path, count, limits)

    return [Instance(mesh, np.eye(4), 0, "")], None


def solid_of(members: list[Instance], mm_per_unit: float) -> Solid:
    corners = np.concatenate(
        [
            np.asarray(block, dtype=np.float64) * mm_per_unit
            for one in members
            for block in corner_blocks(one.mesh, one.transform)
        ]
    )
    points = _welded(corners.reshape(-1, 3))
    corners = corners - points.mean(axis=0)
    volume = np.einsum("ij,ij->i", corners[:, 0], np.cross(corners[:, 1], corners[:, 2])).sum() / 6

    return Solid(points - points.mean(axis=0), np.ptp(points, axis=0), abs(float(volume)))


def _welded(points: Vectors) -> Vectors:
    """Each place once. Two corners on both sides of a rounding border stay two points here;
    the comparison looks for a partner near enough, so that does no harm."""
    _, first = np.unique(np.rint(points / _WELD_MM).astype(np.int64), axis=0, return_index=True)

    return points[np.sort(first)]


# --- Comparing ------------------------------------------------------------------------------------


def compare(first: Solid | None, second: Solid | None) -> ShapeMatch:
    if first is None or second is None:
        return ShapeMatch.NOT_COMPARED

    # Equal points with other surfaces between them are another shape.
    has_same_volume = abs(first.volume - second.volume) <= SAME_VOLUME * max(
        first.volume, second.volume
    )

    if not has_same_volume:
        return ShapeMatch.CLOSE if _is_close(first, second) else ShapeMatch.DIFFERENT

    is_same = _fits_somehow(first.points, second.points)

    if is_same:
        return ShapeMatch.SAME

    mirrored = first.points * np.array([-1.0, 1.0, 1.0])
    is_mirrored = _fits_somehow(mirrored, second.points)

    if is_mirrored:
        return ShapeMatch.MIRRORED

    if is_same is None or is_mirrored is None:
        return ShapeMatch.NOT_COMPARED

    return ShapeMatch.CLOSE if _is_close(first, second) else ShapeMatch.DIFFERENT


def _is_close(first: Solid, second: Solid) -> bool:
    """The size is that in the file or, for a part that lies on another side, by length of side."""
    sizes_agree = bool(
        (np.abs(first.size - second.size) <= CLOSE_SIZE_MM).all()
        or (np.abs(np.sort(first.size) - np.sort(second.size)) <= CLOSE_SIZE_MM).all()
    )
    largest = max(first.volume, second.volume)

    return sizes_agree and abs(first.volume - second.volume) <= CLOSE_VOLUME * largest


def _fits_somehow(first: Vectors, second: Vectors) -> bool | None:
    """Whether some turn lays every point of one on the other. None: too many turns to try."""
    if len(first) < 3 or len(second) < 3:
        return False

    first_radii = np.linalg.norm(first, axis=1)
    second_radii = np.linalg.norm(second, axis=1)

    # Turning changes no distance to the middle. This settles almost every other shape at once.
    if abs(first_radii.max() - second_radii.max()) > _ROUGH_MM:
        return False

    if abs(np.sqrt((first_radii**2).mean()) - np.sqrt((second_radii**2).mean())) > _ROUGH_MM:
        return False

    anchors = _anchors(first, first_radii, second_radii)

    if anchors is None:
        return None

    grid = _Grid(second, _ROUGH_MM)
    exact = _Grid(second, TOLERANCE_MM)
    sample = first[np.linspace(0, len(first) - 1, min(len(first), _SAMPLE)).astype(int)]
    tried = 0

    for turn in _turns(first[list(anchors)], second, second_radii):
        tried += 1

        if tried > _MAX_POSITIONS:
            return None

        if not grid.has_all(sample @ turn):
            continue

        refined = _refined(first, second, turn, grid)

        if (
            refined is not None
            and exact.has_all(refined)
            and _Grid(refined, TOLERANCE_MM).has_all(second)
        ):
            return True

    return False


def _anchors(points: Vectors, radii: Vectors, other_radii: Vectors) -> tuple[int, int] | None:
    """Two points that fix a position, chosen so that few points of the other shape can be them."""
    order = np.sort(other_radii)
    alike = np.searchsorted(order, radii + _ROUGH_MM, "right") - np.searchsorted(
        order, radii - _ROUGH_MM, "left"
    )
    # Near the middle a small error turns the whole shape.
    is_far = radii > 0.3 * radii.max()

    if not is_far.any():
        return None

    first = int(np.flatnonzero(is_far)[np.argmin(alike[is_far])])
    direction = points[first] / radii[first]
    beside = np.linalg.norm(points - np.outer(points @ direction, direction), axis=1)
    is_aside = is_far & (beside > 0.2 * radii.max())

    if not is_aside.any():
        return None

    second = int(np.flatnonzero(is_aside)[np.argmin(alike[is_aside])])

    return first, second


def _turns(anchors: Vectors, others: Vectors, radii: Vectors) -> Iterator[Vectors]:
    """Every turn that lays the two anchors on two points of the other shape."""
    first, second = anchors
    frame = _frame(first, second)
    distance = np.linalg.norm(first - second)
    firsts = others[np.abs(radii - np.linalg.norm(first)) <= _ROUGH_MM]
    seconds = others[np.abs(radii - np.linalg.norm(second)) <= _ROUGH_MM]

    for one in firsts:
        gaps = np.linalg.norm(seconds - one, axis=1)

        for other in seconds[np.abs(gaps - distance) <= 2 * _ROUGH_MM]:
            # Points are rows, so the turn stands behind them.
            yield frame.T @ _frame(one, other)


def _frame(first: Vectors, second: Vectors) -> Vectors:
    """Three axes at right angles, as rows, fixed by two points and the middle."""
    along = first / np.linalg.norm(first)
    across = np.cross(first, second)
    across /= np.linalg.norm(across)

    return np.stack([along, np.cross(across, along), across])


def _refined(first: Vectors, second: Vectors, turn: Vectors, grid: _Grid) -> Vectors | None:
    """The first shape in its best position, from the partner of every point (Kabsch)."""
    turned = first @ turn
    partners = grid.partners(turned)

    if partners is None:
        return None

    matched = second[partners]
    middle = first.mean(axis=0)
    other_middle = matched.mean(axis=0)
    left, _, right = np.linalg.svd((first - middle).T @ (matched - other_middle))
    # Never a mirrored position.
    sign = np.sign(np.linalg.det(left @ right))
    best = left @ np.diag([1.0, 1.0, sign]) @ right
    placed: Vectors = (first - middle) @ best + other_middle

    return placed


class _Grid:
    """Finds a point within a distance, by looking in the cells around it."""

    def __init__(self, points: Vectors, reach: float) -> None:
        self.points = points
        self.reach = reach
        self.cell = 2 * reach
        self.lowest = points.min(axis=0) - 2 * self.cell
        self.spans = np.ceil((points.max(axis=0) - self.lowest) / self.cell).astype(np.int64) + 3
        keys = self._keys(self._cells(points))
        self.order = np.argsort(keys, kind="stable")
        self.keys = keys[self.order]

    def _cells(self, points: Vectors) -> NDArray[np.int64]:
        cells: NDArray[np.int64] = np.floor((points - self.lowest) / self.cell).astype(np.int64)

        return cells

    def _keys(self, cells: NDArray[np.int64]) -> NDArray[np.int64]:
        inside = ((cells >= 0) & (cells < self.spans)).all(axis=1)
        keys = (cells[:, 0] * self.spans[1] + cells[:, 1]) * self.spans[2] + cells[:, 2]

        return np.where(inside, keys, -1)

    def has_all(self, points: Vectors) -> bool:
        return self.partners(points) is not None

    def partners(self, points: Vectors) -> NDArray[np.int64] | None:
        """For every point the number of the nearest one here. None: one of them has none."""
        nearest = np.full(len(points), np.inf)
        found = np.full(len(points), -1, dtype=np.int64)
        # The reach is half a cell, so a partner is in one of the eight cells on that side.
        corner = self._cells(points - self.reach)

        for step in np.ndindex(2, 2, 2):
            keys = self._keys(corner + np.array(step))
            start = np.searchsorted(self.keys, keys, "left")
            end = np.searchsorted(self.keys, keys, "right")
            deepest = int((end - start).max(initial=0))

            for offset in range(deepest):
                at = start + offset
                rows = np.flatnonzero((at < end) & (keys >= 0))
                candidates = self.order[at[rows]]
                gaps = np.linalg.norm(points[rows] - self.points[candidates], axis=1)
                is_nearer = (gaps <= self.reach) & (gaps < nearest[rows])
                nearest[rows[is_nearer]] = gaps[is_nearer]
                found[rows[is_nearer]] = candidates[is_nearer]

        return None if (found < 0).any() else found

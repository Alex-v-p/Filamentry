"""Size and fingerprint of the placed shapes."""

import hashlib
import json
from dataclasses import dataclass
from decimal import Decimal

import numpy as np

from filamentry.imports.parsing.scene import Instance, Points, damaged_mesh
from filamentry.imports.parsing.types import ParsedGeometry

_MILLIUNIT = Decimal("0.001")
# Far beyond any printer; keeps sizes and their squares finite.
_MAX_EXTENT = 1e9


@dataclass(frozen=True)
class _ShapeMeasure:
    """Figures of one placed mesh that do not change when it is moved or rotated."""

    triangles: int
    area: float
    volume: float
    spread: tuple[float, ...]  # principal second moments of the surface
    centre: Points


def _measure(corners: Points) -> _ShapeMeasure:
    """``corners`` is (triangles, 3 corners, 3 axes)."""
    edge_one = corners[:, 1] - corners[:, 0]
    edge_two = corners[:, 2] - corners[:, 0]
    areas = np.linalg.norm(np.cross(edge_one, edge_two), axis=1) / 2
    middles = corners.mean(axis=1)

    area = float(areas.sum())
    centre = (middles * areas[:, None]).sum(axis=0) / area if area else middles.mean(axis=0)

    # Measured from the centre, so an open mesh gives the same volume wherever it stands.
    local = corners - centre
    volume = np.einsum("ij,ij->", local[:, 0], np.cross(local[:, 1], local[:, 2])) / 6

    offsets = middles - centre
    moments = np.linalg.eigvalsh((offsets * areas[:, None]).T @ offsets)

    return _ShapeMeasure(
        len(corners), area, abs(float(volume)), tuple(float(m) for m in moments), centre
    )


def _rounded(value: float, scale: float) -> str:
    # Values that are only rounding noise next to the shape's size count as zero.
    return f"{value:.4g}" if abs(value) > 1e-6 * scale else "0"


def _fingerprint(groups: dict[int, list[_ShapeMeasure]]) -> str:
    """A hash of the distinct assembled shapes.

    Moving, rotating, renaming, copying or re-ordering objects and changing settings keep it.
    Limits: a mirrored shape has the same figures; a part turned about its own centre inside an
    assembly can go unnoticed; re-meshing the same design (other triangles) changes it; and a
    figure that lies exactly on a rounding boundary can flip between two exports. So equality is
    strong evidence of the same shape, and inequality is only a reason to ask.
    """
    shapes = set()

    for measures in groups.values():
        total_area = sum(m.area for m in measures)
        weights = [m.area / total_area if total_area else 1 / len(measures) for m in measures]
        middle = sum(weight * m.centre for weight, m in zip(weights, measures, strict=True))
        size = max(total_area**0.5, 1e-9)

        parts = sorted(
            (
                m.triangles,
                _rounded(m.area, size**2),
                _rounded(m.volume, size**3),
                *(_rounded(moment, size**4) for moment in sorted(m.spread)),
                _rounded(float(np.linalg.norm(m.centre - middle)), size),
            )
            for m in measures
        )
        shapes.add(json.dumps(parts))

    return hashlib.sha256("\n".join(sorted(shapes)).encode()).hexdigest()


def _size(value: float) -> Decimal:
    return Decimal(value).quantize(_MILLIUNIT)


@dataclass(frozen=True)
class GroupShape:
    """The placed shape of one build item."""

    measures: list[_ShapeMeasure]
    lower: Points
    upper: Points

    @property
    def triangle_count(self) -> int:
        return sum(measure.triangles for measure in self.measures)

    @property
    def size(self) -> tuple[Decimal, Decimal, Decimal]:
        x, y, z = (_size(float(side)) for side in self.upper - self.lower)

        return x, y, z

    @property
    def fingerprint(self) -> str:
        return _fingerprint({0: self.measures})


def measure_groups(instances: list[Instance]) -> dict[int, GroupShape]:
    groups: dict[int, GroupShape] = {}

    for instance in instances:
        corners = instance.placed_vertices()[instance.mesh.triangles]

        if not len(corners):
            continue

        if not (np.abs(corners) <= _MAX_EXTENT).all():
            raise damaged_mesh()

        lower = corners.min(axis=(0, 1))
        upper = corners.max(axis=(0, 1))
        known = groups.get(instance.group)

        if known is None:
            groups[instance.group] = GroupShape([_measure(corners)], lower, upper)
        else:
            known.measures.append(_measure(corners))
            groups[instance.group] = GroupShape(
                known.measures,
                np.minimum(known.lower, lower),
                np.maximum(known.upper, upper),
            )

    return groups


def describe_geometry(
    instances: list[Instance], groups: dict[int, GroupShape], unit: str | None
) -> ParsedGeometry | None:
    if not groups:
        return None

    whole = GroupShape(
        [measure for group in groups.values() for measure in group.measures],
        np.stack([group.lower for group in groups.values()]).min(axis=0),
        np.stack([group.upper for group in groups.values()]).max(axis=0),
    )
    size_x, size_y, size_z = whole.size

    return ParsedGeometry(
        size_x=size_x,
        size_y=size_y,
        size_z=size_z,
        unit=unit,
        triangle_count=whole.triangle_count,
        component_names=tuple(i.name for i in instances if len(i.mesh.triangles)),
        fingerprint=_fingerprint({number: group.measures for number, group in groups.items()}),
    )

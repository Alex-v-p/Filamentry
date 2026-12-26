"""Size of the placed shapes, and their fingerprints."""

import hashlib
from dataclasses import dataclass
from decimal import Decimal

import numpy as np

from filamentry.imports.parsing.fingerprint import (
    scale_of,
    shape_fingerprint,
    side_down,
    stretch_of,
)
from filamentry.imports.parsing.holes import MAX_TRIANGLES_FOR_HOLES, open_edges
from filamentry.imports.parsing.scene import (
    Instance,
    Points,
    corner_blocks,
    damaged_mesh,
)
from filamentry.imports.parsing.types import ParsedGeometry, ParsedVector

_MILLIUNIT = Decimal("0.001")
# Far beyond any printer; keeps sizes and their squares finite.
_MAX_EXTENT = 1e9

_VECTOR_STEP = Decimal("0.00001")
# A scale that the fingerprint rounds to 100 %.
_FULL_SIZE_TOLERANCE = 0.00005


def _size(value: float) -> Decimal:
    return Decimal(value).quantize(_MILLIUNIT)


@dataclass(frozen=True)
class GroupShape:
    """The placed shape of one build item."""

    triangle_count: int
    lower: Points
    upper: Points
    fingerprint: str
    # Without its scale; then how it is placed.
    mesh_fingerprint: str
    scale: ParsedVector
    down: ParsedVector

    @property
    def size(self) -> tuple[Decimal, Decimal, Decimal]:
        x, y, z = (_size(float(side)) for side in self.upper - self.lower)

        return x, y, z


def _bounds(instances: list[Instance]) -> tuple[Points, Points]:
    lower = np.full(3, np.inf)
    upper = np.full(3, -np.inf)

    for instance in instances:
        for corners in corner_blocks(instance.mesh, instance.transform):
            if not (np.abs(corners) <= _MAX_EXTENT).all():
                raise damaged_mesh()

            lower = np.minimum(lower, corners.min(axis=(0, 1)))
            upper = np.maximum(upper, corners.max(axis=(0, 1)))

    return lower, upper


def measure_groups(instances: list[Instance], unit: str | None = None) -> dict[int, GroupShape]:
    members: dict[int, list[Instance]] = {}

    for instance in instances:
        if len(instance.mesh.triangles):
            members.setdefault(instance.group, []).append(instance)

    groups: dict[int, GroupShape] = {}
    # Copies of one object are hashed once.
    fingerprints: dict[object, tuple[str, str]] = {}

    for number, group in members.items():
        lower, upper = _bounds(group)
        placement = group[0].placement
        identity = (
            stretch_of(placement)[0].tobytes(),
            tuple((id(instance.mesh), instance.local.tobytes()) for instance in group),
        )

        if identity not in fingerprints:
            fingerprints[identity] = _fingerprints(group, unit)

        placed_shape, own_shape = fingerprints[identity]
        groups[number] = GroupShape(
            triangle_count=sum(len(instance.mesh.triangles) for instance in group),
            lower=lower,
            upper=upper,
            fingerprint=placed_shape,
            mesh_fingerprint=own_shape,
            scale=_vector(scale_of(placement)),
            down=_vector(side_down(placement)),
        )

    return groups


def _fingerprints(group: list[Instance], unit: str | None) -> tuple[str, str]:
    """As placed, and without the scale. Most objects lie at 100 %, and then they are equal."""
    parts = [(instance.mesh, instance.local) for instance in group]
    placement = group[0].placement
    placed_shape = shape_fingerprint(parts, placement, unit)

    if np.allclose(scale_of(placement), 1, rtol=0, atol=_FULL_SIZE_TOLERANCE):
        return placed_shape, placed_shape

    return placed_shape, shape_fingerprint(parts, placement, unit, with_scale=False)


def _vector(values: tuple[float, float, float]) -> ParsedVector:
    x, y, z = (Decimal(value).quantize(_VECTOR_STEP) + 0 for value in values)

    return x, y, z


def is_closed(instances: list[Instance]) -> bool | None:
    """False: a mesh has holes. None: not checked, because it is too large or there is none.

    A closed mesh has two triangles at every edge, or another even number where shapes touch.
    """
    meshes = {id(one.mesh): one.mesh for one in instances if len(one.mesh.triangles)}

    if not meshes or sum(len(one.triangles) for one in meshes.values()) > MAX_TRIANGLES_FOR_HOLES:
        return None

    return all(len(open_edges(mesh)) == 0 for mesh in meshes.values())


def describe_geometry(
    instances: list[Instance], groups: dict[int, GroupShape], unit: str | None
) -> ParsedGeometry | None:
    if not groups:
        return None

    lower = np.stack([group.lower for group in groups.values()]).min(axis=0)
    upper = np.stack([group.upper for group in groups.values()]).max(axis=0)
    size_x, size_y, size_z = (_size(float(side)) for side in upper - lower)

    # The distinct assembled shapes: copying or re-ordering objects changes nothing.
    shapes = sorted({group.fingerprint for group in groups.values()})

    return ParsedGeometry(
        size_x=size_x,
        size_y=size_y,
        size_z=size_z,
        unit=unit,
        triangle_count=sum(group.triangle_count for group in groups.values()),
        component_names=tuple(i.name for i in instances if len(i.mesh.triangles)),
        fingerprint=hashlib.sha256("\n".join(shapes).encode()).hexdigest(),
    )

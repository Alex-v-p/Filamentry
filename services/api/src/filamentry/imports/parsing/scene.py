"""Meshes and where they are placed, independent of the file format they came from.

Transforms are 4x4 matrices for row vectors, as 3MF writes them: ``point @ matrix``.
"""

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from numpy.typing import NDArray

from filamentry.imports.parsing.types import ParseRefused

Points = NDArray[np.floating[Any]]
Indices = NDArray[np.integer[Any]]
Matrix = NDArray[np.float64]

# Work on large meshes goes block by block, so that 10 million triangles fit the memory limit.
BLOCK_TRIANGLES = 250_000


class TooComplex(Exception):
    """The shapes are too large to measure or draw. The rest of the file is still read."""


@dataclass(frozen=True, eq=False)
class Mesh:
    vertices: Points  # (n, 3)
    triangles: Indices  # (m, 3)


def place(points: Points, matrix: Matrix) -> Points:
    # Overflow gives infinity, which the measurement refuses.
    with np.errstate(over="ignore", invalid="ignore"):
        return points @ matrix[:3, :3] + matrix[3, :3]


def corner_blocks(mesh: Mesh, matrix: Matrix) -> Iterator[Points]:
    """The placed corners as (triangles, 3 corners, 3 axes), one bounded block at a time."""
    for start in range(0, len(mesh.triangles), BLOCK_TRIANGLES):
        yield place(mesh.vertices[mesh.triangles[start : start + BLOCK_TRIANGLES]], matrix)


@dataclass(frozen=True, eq=False)
class ShapeLabel:
    """What the preview says about a shape, so that the viewer can tell which is which.

    None means that the file doesn't say.
    """

    object_key: str | None = None  # a ParsedObject.key
    plate: str | None = None  # the slicer's plate id
    copy: int = 0  # which copy of the object, from 0
    shape: int = 0  # which shape within that copy, from 0
    assembled: Matrix | None = None  # where it sits in the finished model
    # By source ("file_shape", "file_plate"), the main colour first.
    colours: Mapping[str, tuple[str, ...]] = field(default_factory=dict)


@dataclass(frozen=True, eq=False)
class Instance:
    """One mesh at one place."""

    mesh: Mesh
    local: Matrix  # relative to the build item: the component transforms
    group: int  # instances of one assembled object share it
    name: str
    placement: Matrix = field(default_factory=lambda: np.eye(4))  # the build item's transform
    part_id: str = ""  # the slicer's id of this shape within its object
    label: ShapeLabel = field(default_factory=ShapeLabel)

    @property
    def transform(self) -> Matrix:
        with np.errstate(over="ignore", invalid="ignore"):
            return self.local @ self.placement

    def placed_vertices(self) -> Points:
        return place(self.mesh.vertices, self.transform)


def damaged_mesh() -> ParseRefused:
    return ParseRefused(
        "damaged_mesh",
        "The model is damaged: a corner is not a number or a triangle points to a missing corner.",
    )


def build_mesh(coordinates: Points, indices: Indices) -> Mesh:
    vertices = coordinates.reshape(-1, 3)
    triangles = indices.reshape(-1, 3)

    if not np.isfinite(vertices).all():
        raise damaged_mesh()

    if triangles.size and (triangles.min() < 0 or triangles.max() >= len(vertices)):
        raise damaged_mesh()

    return Mesh(vertices, triangles)

"""Meshes and where they are placed, independent of the file format they came from.

Transforms are 4x4 matrices for row vectors, as 3MF writes them: ``point @ matrix``.
"""

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from filamentry.imports.parsing.types import ParseRefused

Points = NDArray[np.float64]
Indices = NDArray[np.int64]
Matrix = NDArray[np.float64]


class TooComplex(Exception):
    """The shapes are too large to measure or draw. The rest of the file is still read."""


@dataclass(frozen=True, eq=False)
class Mesh:
    vertices: Points  # (n, 3)
    triangles: Indices  # (m, 3)


@dataclass(frozen=True, eq=False)
class Instance:
    """One mesh at one place."""

    mesh: Mesh
    transform: Matrix
    group: int  # instances of one assembled object share it
    name: str

    def placed_vertices(self) -> Points:
        # Overflow gives infinity, which the measurement refuses.
        with np.errstate(over="ignore", invalid="ignore"):
            return self.mesh.vertices @ self.transform[:3, :3] + self.transform[3, :3]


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

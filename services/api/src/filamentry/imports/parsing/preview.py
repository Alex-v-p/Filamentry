"""The preview mesh: simplified when large, written as binary glTF with one node per component.

Copies of one object share one mesh and differ by the matrix of their node.
"""

import json
import struct
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import numpy as np

from filamentry.imports.parsing.assembled import column_major, node_extras
from filamentry.imports.parsing.scene import (
    Indices,
    Instance,
    Matrix,
    Points,
    corner_blocks,
    place,
)

_MAX_COARSENINGS = 24
# Triangles kept for every component before the rest of the budget is shared out by area.
_MIN_SHARE = 64
# Three cell numbers are packed into one 64 bit key.
_CELL_BITS = 21
# A box with its triangles facing out; corner n takes axis a from the upper end if bit a is set.
_BOX_TRIANGLES = (
    (0, 2, 3),
    (0, 3, 1),
    (4, 5, 7),
    (4, 7, 6),
    (0, 1, 5),
    (0, 5, 4),
    (2, 6, 7),
    (2, 7, 3),
    (0, 4, 6),
    (0, 6, 2),
    (1, 3, 7),
    (1, 7, 5),
)


@dataclass(frozen=True, eq=False)
class PreviewNode:
    name: str
    vertices: Points
    # (n, 3); (n, 2) for the lines around holes.
    triangles: Indices
    # Where the node puts its corners; None: they are placed already.
    matrix: Matrix | None = None
    extras: Mapping[str, Any] = field(default_factory=dict)


def _weld(vertices: Points, triangles: Indices) -> tuple[Points, Indices]:
    unique, position = np.unique(vertices, axis=0, return_inverse=True)

    return unique, position.reshape(-1)[triangles]


def _compact(vertices: Points, triangles: Indices) -> tuple[Points, Indices]:
    used, position = np.unique(triangles, return_inverse=True)

    return vertices[used], position.reshape(triangles.shape)


def _distinct(triangles: Indices) -> Indices:
    _, first = np.unique(np.sort(triangles, axis=1), axis=0, return_index=True)

    return triangles[np.sort(first)]


def _keys(corners: Points, lower: Points, cell: float) -> np.ndarray:
    cells = np.floor((corners - lower) / cell).astype(np.int64)

    return (cells[..., 0] << 2 * _CELL_BITS) | (cells[..., 1] << _CELL_BITS) | cells[..., 2]


def _cluster(
    instance: Instance, lower: Points, cell: float, limit: int
) -> tuple[Points, Indices] | None:
    """Merges all corners inside one grid cell into their average and drops collapsed triangles.

    Works block by block. None when the cells are too small to get within ``limit`` triangles.
    """
    keys = np.empty(0, dtype=np.int64)

    for corners in corner_blocks(instance.mesh, instance.transform):
        keys = np.union1d(keys, _keys(corners, lower, cell))

        if len(keys) > 6 * limit + 1000:
            return None

    sums = np.zeros((len(keys), 3))
    counts = np.zeros(len(keys))
    triangles: Indices = np.empty((0, 3), dtype=np.int64)

    for corners in corner_blocks(instance.mesh, instance.transform):
        position = np.searchsorted(keys, _keys(corners, lower, cell))
        flat = position.reshape(-1)

        counts += np.bincount(flat, minlength=len(keys))

        for axis in range(3):
            weights = corners[..., axis].reshape(-1)
            sums[:, axis] += np.bincount(flat, weights=weights, minlength=len(keys))

        a, b, c = position.T
        kept = position[(a != b) & (b != c) & (a != c)]
        triangles = _distinct(np.concatenate([triangles, kept]))

        if len(triangles) > limit:
            return None

    return _compact(sums / counts[:, None], triangles)


def _surface_area(instance: Instance) -> float:
    total = 0.0

    for corners in corner_blocks(instance.mesh, instance.transform):
        cross = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
        total += float(np.linalg.norm(cross, axis=1).sum() / 2)

    return total


def _bounds(instance: Instance) -> tuple[Points, Points]:
    lows, highs = zip(
        *(
            (corners.min(axis=(0, 1)), corners.max(axis=(0, 1)))
            for corners in corner_blocks(instance.mesh, instance.transform)
        ),
        strict=True,
    )

    return np.min(lows, axis=0), np.max(highs, axis=0)


def _box(lower: Points, upper: Points) -> tuple[Points, Indices]:
    vertices = np.array(
        [
            [(upper if number >> axis & 1 else lower)[axis] for axis in range(3)]
            for number in range(8)
        ]
    )

    return vertices, np.array(_BOX_TRIANGLES)


def _original(instance: Instance) -> tuple[Points, Indices]:
    return _weld(instance.placed_vertices(), instance.mesh.triangles)


def _outward(instance: Instance, triangles: Indices) -> Indices:
    """A mirroring transform turns every triangle inside out, so its corner order is reversed."""
    mirrored = np.linalg.det(instance.transform[:3, :3]) < 0

    return triangles[:, ::-1] if mirrored else triangles


def _simplified(instance: Instance, area: float, share: int) -> tuple[Points, Indices]:
    """One component within its share of triangles. It is never left out."""
    if len(instance.mesh.triangles) <= share:
        vertices, triangles = _original(instance)

        return vertices, _outward(instance, triangles)

    lower, upper = _bounds(instance)
    finest = float((upper - lower).max()) / (2**_CELL_BITS - 2)
    # A surface of area A on a grid of cell size c keeps roughly 2A / c² triangles.
    cell = max((2 * area / share) ** 0.5, finest, 1e-6)

    for _ in range(_MAX_COARSENINGS):
        clustered = _cluster(instance, lower, cell, share)

        if clustered is None:
            cell *= 1.4
            continue

        vertices, triangles = clustered

        if len(triangles):
            return vertices, _outward(instance, triangles)

        break

    # The whole component fell into too few cells: its outline still shows that it is there.
    return _box(lower, upper)


def _shares(instances: list[Instance], max_triangles: int) -> list[int]:
    """Every component gets a few triangles; the rest is shared out by surface area."""
    areas = [_surface_area(instance) for instance in instances]
    reserved = min(max_triangles // len(instances), _MIN_SHARE)
    spare = max_triangles - reserved * len(instances)
    total_area = sum(areas) or 1.0

    return [max(reserved + int(spare * area / total_area), 1) for area in areas]


def _is_sheared(matrix: Matrix) -> bool:
    """A glTF node can only move, turn and scale, so a sheared shape has to be placed here."""
    axes = matrix[:3, :3]
    lengths = np.linalg.norm(axes, axis=1)

    if not (lengths > 1e-9).all():
        return True

    cosines = (axes / lengths[:, None]) @ (axes / lengths[:, None]).T

    return bool((np.abs(cosines - np.eye(3)) > 1e-5).any())


def _copy_keys(instances: list[Instance]) -> list[tuple[int, bytes] | None]:
    """Instances with the same key can share a mesh; None: this one has a mesh of its own."""
    keys = [
        None if _is_sheared(one.placement) else (id(one.mesh), one.local.tobytes())
        for one in instances
    ]
    copies = Counter(keys)

    return [key if key is not None and copies[key] > 1 else None for key in keys]


def build_preview(instances: list[Instance], max_triangles: int) -> tuple[list[PreviewNode], bool]:
    """Returns the nodes, one per instance that has triangles, and whether they were simplified."""
    instances = [i for i in instances if len(i.mesh.triangles)]
    simplified = sum(len(i.mesh.triangles) for i in instances) > max_triangles
    # Nothing is simplified when everything fits.
    shares = (
        _shares(instances, max_triangles)
        if simplified
        else [len(i.mesh.triangles) for i in instances]
    )
    keys = _copy_keys(instances)
    smallest_share: dict[tuple[int, bytes], int] = {}

    for key, share in zip(keys, shares, strict=True):
        if key is not None:
            smallest_share[key] = min(share, smallest_share.get(key, share))

    shared: dict[tuple[int, bytes], tuple[Points, Indices]] = {}
    nodes = []

    for instance, share, key in zip(instances, shares, keys, strict=True):
        matrix = None

        if key is None:
            vertices, triangles = _shape(instance, share, simplified)
        else:
            # In the coordinates of the object; the node's matrix places the copy.
            unplaced = replace(instance, placement=np.eye(4))
            matrix = instance.placement

            if key not in shared:
                shared[key] = _shape(unplaced, smallest_share[key], simplified)

            vertices, triangles = shared[key]

        extras = node_extras(instance, matrix)
        nodes.append(PreviewNode(instance.name, vertices, triangles, matrix, extras))

    return nodes, simplified


def _shape(instance: Instance, share: int, simplified: bool) -> tuple[Points, Indices]:
    if not simplified:
        vertices, triangles = _original(instance)

        return vertices, _outward(instance, triangles)

    return _simplified(instance, _surface_area(instance), share)


def placed(nodes: Sequence[PreviewNode]) -> list[PreviewNode]:
    """The nodes with their corners where they stand, for drawing the thumbnail."""
    return [
        node
        if node.matrix is None
        else replace(node, vertices=place(node.vertices, node.matrix), matrix=None)
        for node in nodes
    ]


def write_glb(
    path: Path,
    nodes: list[PreviewNode],
    unit: str | None,
    simplified: bool,
    *,
    outlines: Sequence[PreviewNode] = (),
) -> None:
    """``outlines`` are the lines around holes."""
    binary = bytearray()
    views: list[dict[str, int]] = []
    accessors: list[dict[str, object]] = []
    meshes: list[dict[str, object]] = []

    def add_accessor(data: np.ndarray, target: int, details: dict[str, object]) -> int:
        views.append(
            {"buffer": 0, "byteOffset": len(binary), "byteLength": data.nbytes, "target": target}
        )
        binary.extend(data.tobytes())
        accessors.append({"bufferView": len(views) - 1, **details})

        return len(accessors) - 1

    mesh_numbers: dict[tuple[int, int], int] = {}
    node_entries: list[dict[str, object]] = []

    def add_mesh(node: PreviewNode) -> int:
        positions = node.vertices.astype("<f4")
        indices = node.triangles.astype("<u4").reshape(-1)

        # 5126 float, 5125 unsigned int; 34962 and 34963 are the vertex and index buffer targets.
        position = add_accessor(
            positions,
            34962,
            {
                "componentType": 5126,
                "count": len(positions),
                "type": "VEC3",
                "min": positions.min(axis=0).tolist(),
                "max": positions.max(axis=0).tolist(),
            },
        )
        index = add_accessor(
            indices, 34963, {"componentType": 5125, "count": len(indices), "type": "SCALAR"}
        )
        primitive: dict[str, object] = {"attributes": {"POSITION": position}, "indices": index}

        if node.triangles.shape[1] == 2:
            primitive["mode"] = 1  # lines

        meshes.append({"primitives": [primitive]})

        return len(meshes) - 1

    for node in [*nodes, *outlines]:
        arrays = (id(node.vertices), id(node.triangles))

        if arrays not in mesh_numbers:
            mesh_numbers[arrays] = add_mesh(node)

        entry: dict[str, object] = {"name": node.name, "mesh": mesh_numbers[arrays]}

        if node.matrix is not None:
            entry["matrix"] = column_major(node.matrix)

        if node.extras:
            entry["extras"] = dict(node.extras)

        node_entries.append(entry)

    document = {
        "asset": {
            "version": "2.0",
            "generator": "filamentry",
            "extras": {"unit": unit, "up": "z", "simplified": simplified},
        },
        "scene": 0,
        "scenes": [{"nodes": list(range(len(node_entries)))}],
        "nodes": node_entries,
        "meshes": meshes,
        "accessors": accessors,
        "bufferViews": views,
        "buffers": [{"byteLength": len(binary)}],
    }

    text = json.dumps(document, separators=(",", ":")).encode()
    text += b" " * (-len(text) % 4)
    binary.extend(b"\0" * (-len(binary) % 4))

    total = 12 + 8 + len(text) + 8 + len(binary)

    with path.open("wb") as target:
        target.write(struct.pack("<4sII", b"glTF", 2, total))
        target.write(struct.pack("<I4s", len(text), b"JSON") + text)
        target.write(struct.pack("<I4s", len(binary), b"BIN\0") + binary)


def read_description(path: Path) -> dict[str, Any]:
    """The JSON part of a preview, without its numbers."""
    with path.open("rb") as source:
        header = source.read(20)
        length = struct.unpack_from("<I", header, 12)[0]
        description: dict[str, Any] = json.loads(source.read(length))

    return description


def _is_surface(mesh: Mapping[str, Any]) -> bool:
    """Triangles, not the lines around holes."""
    return bool(mesh["primitives"][0].get("mode", 4) == 4)


def triangle_count(path: Path) -> int:
    """How many triangles the viewer draws, copies included."""
    description = read_description(path)
    per_mesh = []

    for mesh in description["meshes"]:
        indices = description["accessors"][mesh["primitives"][0]["indices"]]["count"]
        per_mesh.append(indices // 3 if _is_surface(mesh) else 0)

    return sum(per_mesh[node["mesh"]] for node in description["nodes"])


def hole_count(path: Path) -> int | None:
    """The holes of all shapes, copies counted once. None: nobody looked."""
    description = read_description(path)
    # Nodes of copies share a mesh. The lines around holes are no shapes.
    counts = {
        node["mesh"]: node.get("extras", {}).get("hole_count")
        for node in description["nodes"]
        if _is_surface(description["meshes"][node["mesh"]])
    }
    found = [count for count in counts.values() if count is not None]

    return sum(found) if found else None

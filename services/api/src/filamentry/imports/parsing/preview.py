"""The preview mesh: simplified when large, written as binary glTF with one node per component."""

import json
import struct
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from filamentry.imports.parsing.scene import Indices, Instance, Points

_MAX_COARSENINGS = 24


@dataclass(frozen=True, eq=False)
class PreviewNode:
    name: str
    vertices: Points
    triangles: Indices


def _weld(vertices: Points, triangles: Indices) -> tuple[Points, Indices]:
    unique, position = np.unique(vertices, axis=0, return_inverse=True)

    return unique, position.reshape(-1)[triangles]


def _cluster(vertices: Points, triangles: Indices, cell: float) -> tuple[Points, Indices]:
    """Merges all corners inside one grid cell into their average and drops collapsed triangles."""
    cells = np.floor((vertices - vertices.min(axis=0)) / cell).astype(np.int64)
    _, position = np.unique(cells, axis=0, return_inverse=True)
    position = position.reshape(-1)

    counts = np.bincount(position)
    merged = np.stack(
        [np.bincount(position, weights=vertices[:, axis]) / counts for axis in range(3)], axis=1
    )

    remapped = position[triangles]
    a, b, c = remapped.T
    remapped = remapped[(a != b) & (b != c) & (a != c)]
    _, first = np.unique(np.sort(remapped, axis=1), axis=0, return_index=True)

    return merged, remapped[np.sort(first)]


def _surface_area(instance: Instance) -> float:
    corners = instance.placed_vertices()[instance.mesh.triangles]
    cross = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])

    return float(np.linalg.norm(cross, axis=1).sum() / 2)


def build_preview(instances: list[Instance], max_triangles: int) -> tuple[list[PreviewNode], bool]:
    """Returns the nodes and whether they were simplified."""
    instances = [i for i in instances if len(i.mesh.triangles)]

    if sum(len(i.mesh.triangles) for i in instances) <= max_triangles:
        nodes = [
            PreviewNode(i.name, *_weld(i.placed_vertices(), i.mesh.triangles)) for i in instances
        ]

        return nodes, False

    # A surface of area A on a grid of cell size c keeps roughly 2A / c² triangles.
    area = sum(_surface_area(instance) for instance in instances)
    cell = max((2 * area / max_triangles) ** 0.5, 1e-6)

    for _ in range(_MAX_COARSENINGS):
        nodes = []
        total = 0

        for instance in instances:
            vertices, triangles = _cluster(
                instance.placed_vertices(), instance.mesh.triangles, cell
            )
            total += len(triangles)

            if total > max_triangles:
                break

            if len(triangles):
                nodes.append(PreviewNode(instance.name, *_compact(vertices, triangles)))

        if total <= max_triangles and nodes:
            return nodes, True

        cell *= 1.4

    return _sample(instances, max_triangles), True


def _compact(vertices: Points, triangles: Indices) -> tuple[Points, Indices]:
    used, position = np.unique(triangles, return_inverse=True)

    return vertices[used], position.reshape(triangles.shape)


def _sample(instances: list[Instance], max_triangles: int) -> list[PreviewNode]:
    """Last resort when clustering cannot reach the budget: keep every n-th triangle."""
    total = sum(len(i.mesh.triangles) for i in instances)
    step = -(-total // max(max_triangles - len(instances), 1))

    return [
        PreviewNode(i.name, *_compact(i.placed_vertices(), i.mesh.triangles[::step]))
        for i in instances
    ]


def write_glb(path: Path, nodes: list[PreviewNode], unit: str | None, simplified: bool) -> None:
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

    for node in nodes:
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
        meshes.append({"primitives": [{"attributes": {"POSITION": position}, "indices": index}]})

    document = {
        "asset": {
            "version": "2.0",
            "generator": "filamentry",
            "extras": {"unit": unit, "up": "z", "simplified": simplified},
        },
        "scene": 0,
        "scenes": [{"nodes": list(range(len(nodes)))}],
        "nodes": [{"name": node.name, "mesh": number} for number, node in enumerate(nodes)],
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

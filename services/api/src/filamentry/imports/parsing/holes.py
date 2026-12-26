"""Where a surface is open: the edges that border a hole, how many holes there are, and the
lines that show them in the preview.
"""

from collections import Counter
from dataclasses import replace

import numpy as np
from numpy.typing import NDArray

from filamentry.imports.parsing.preview import PreviewNode
from filamentry.imports.parsing.scene import Instance, Mesh

# Looking for holes sorts every edge. Above this it isn't done, so that reading stays quick.
MAX_TRIANGLES_FOR_HOLES = 1_000_000
# More edges than this are only counted, not drawn.
MAX_DRAWN_EDGES = 20_000
# Corners in the same cell of a grid with this many cells along the longest side are one corner:
# some programs round each triangle of an STL on its own. Three such numbers fit in 63 bits.
_GRID_BITS = 20


def open_edges(mesh: Mesh) -> NDArray[np.int64]:
    """The edges at the rim of a hole, as (edges, 2) vertex numbers of the mesh.

    A closed mesh has two triangles at every edge, or another even number where shapes touch.
    """
    edges = _open_edges_on_grid(mesh, 0.0)

    # Two corners in one place can fall on both sides of a cell's border, so the grid is also
    # tried half a cell further.
    if len(edges):
        shifted = _open_edges_on_grid(mesh, 0.5)

        if len(shifted) < len(edges):
            return shifted

    return edges


def _open_edges_on_grid(mesh: Mesh, shift: float) -> NDArray[np.int64]:
    numbers, first_vertex = _numbered_corners(mesh, shift)
    corners = numbers[mesh.triangles]
    # A triangle that is only a line or a point has no edge that could be open.
    is_flat = (
        (corners[:, 0] == corners[:, 1])
        | (corners[:, 1] == corners[:, 2])
        | (corners[:, 2] == corners[:, 0])
    )
    corners = corners[~is_flat]
    starts = np.concatenate([corners[:, 0], corners[:, 1], corners[:, 2]])
    ends = np.concatenate([corners[:, 1], corners[:, 2], corners[:, 0]])
    # One number per edge, whichever way it runs.
    edges = np.minimum(starts, ends) * len(numbers) + np.maximum(starts, ends)
    found, triangles_at_edge = np.unique(edges, return_counts=True)
    found = found[triangles_at_edge % 2 == 1]

    ends_of_edges = np.stack(np.divmod(found, len(numbers)), axis=1)

    return np.asarray(first_vertex[ends_of_edges], dtype=np.int64)


def _numbered_corners(mesh: Mesh, shift: float) -> tuple[NDArray[np.int64], NDArray[np.int64]]:
    """A number per vertex, the same for vertices in one place: an STL repeats every corner.

    Also, per number, one vertex that has it.
    """
    vertices = np.asarray(mesh.vertices, dtype=np.float64)
    lowest = vertices.min(axis=0)
    extent = float((vertices.max(axis=0) - lowest).max()) or 1.0
    # One less than the grid holds, so that the last corner and the shift stay inside.
    cells = (vertices - lowest) / extent * (2**_GRID_BITS - 2) + shift
    x, y, z = cells.astype(np.int64).T
    places = (x << (2 * _GRID_BITS)) | (y << _GRID_BITS) | z
    _, first_vertex, numbers = np.unique(places, return_index=True, return_inverse=True)

    return numbers.astype(np.int64), first_vertex.astype(np.int64)


def _count_holes(edges: NDArray[np.int64]) -> int:
    """Edges that hang together border the same hole.

    Every round, each group of corners joins its lowest numbered neighbour. That at least halves
    the groups that have a neighbour, so a long rim takes few rounds, however it is numbered.
    """
    used, ends = np.unique(edges, return_inverse=True)
    a, b = ends.reshape(edges.shape).T
    count = len(used)

    while len(a):
        groups = np.arange(count)
        # A group without a neighbour is a finished hole and stays itself.
        joins = np.full(count, count)
        np.minimum.at(joins, a, b)
        np.minimum.at(joins, b, a)
        joins = np.where(joins == count, groups, joins)

        # Of two groups that chose each other, the lowest stays. Longer circles cannot happen.
        stays = (joins[joins] == groups) & (groups < joins)
        joins = np.where(stays, groups, joins)

        while not np.array_equal(joins, joins[joins]):
            joins = joins[joins]

        left, numbers = np.unique(joins, return_inverse=True)
        count = len(left)
        a, b = numbers[a], numbers[b]
        is_between_groups = a != b
        a, b = a[is_between_groups], b[is_between_groups]

    return count


def _is_flat(mesh: Mesh) -> bool:
    """A surface without thickness is no solid, so its rim is no hole in one."""
    return bool((np.ptp(mesh.vertices, axis=0) == 0).any())


def find_holes(
    instances: list[Instance], nodes: list[PreviewNode]
) -> tuple[list[PreviewNode], list[PreviewNode]]:
    """Looks at the original meshes; ``nodes`` are their preview, in the same order.

    Gives the nodes with the number of holes of their shape, and the line nodes around the holes,
    which have no count. A count is None when nobody looked.
    """
    meshes = {id(one.mesh): one.mesh for one in instances if not _is_flat(one.mesh)}

    if not meshes or sum(len(mesh.triangles) for mesh in meshes.values()) > MAX_TRIANGLES_FOR_HOLES:
        return nodes, []

    edges = {key: open_edges(mesh) for key, mesh in meshes.items()}
    counts = {key: _count_holes(found) for key, found in edges.items()}
    labelled = [
        replace(node, extras={**node.extras, "hole_count": counts.get(id(one.mesh))})
        for one, node in zip(instances, nodes, strict=True)
    ]
    # Stopgap until the viewer matches lines to their shape by ``extras.shape``. Now it takes the
    # first shape of the copy, so lines of an item with several shapes could show on the wrong one.
    shapes_in_item = Counter(one.group for one in instances)
    outlined = [
        (one, node)
        for one, node in zip(instances, nodes, strict=True)
        if len(edges.get(id(one.mesh), ())) and shapes_in_item[one.group] == 1
    ]
    drawn = sum(len(edges[id(one.mesh)]) for one, _ in outlined)
    outlines: list[PreviewNode] = []

    if drawn <= MAX_DRAWN_EDGES:
        # Copies share their lines as they share their shape.
        shared: dict[int, PreviewNode] = {}

        for one, node in outlined:
            lines = shared.get(id(node.vertices))

            if lines is None:
                lines = shared[id(node.vertices)] = _outline(one, node, edges[id(one.mesh)])

            outlines.append(replace(lines, name=node.name, matrix=node.matrix, extras=node.extras))

    return labelled, outlines


def _outline(instance: Instance, node: PreviewNode, edges: NDArray[np.int64]) -> PreviewNode:
    """The lines stand where their shape stands, also when the shape is moved."""
    used, position = np.unique(edges, return_inverse=True)
    # A node with its own matrix keeps its corners in the coordinates of the object.
    transform = instance.local if node.matrix is not None else instance.transform
    vertices = instance.mesh.vertices[used] @ transform[:3, :3] + transform[3, :3]

    return replace(node, vertices=vertices, triangles=position.reshape(edges.shape))

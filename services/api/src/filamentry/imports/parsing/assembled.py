"""What the preview says about each shape of a 3MF: its object, plate and copy, its colour in the
file, and where it sits in the assembled model.
"""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any

import numpy as np

from filamentry.imports.parsing.archive import Archive
from filamentry.imports.parsing.assembly import Assembly
from filamentry.imports.parsing.config3mf import (
    MODEL_SETTINGS,
    ModelSettings,
    ProjectSettings,
)
from filamentry.imports.parsing.orca_names import EXTRUDER
from filamentry.imports.parsing.safe_xml import XmlBudget, stream_xml
from filamentry.imports.parsing.scene import Instance, Matrix, ShapeLabel
from filamentry.imports.parsing.types import ParsedPlate, ParseLimits, ParseRefused

# Build items and assemble items are both written as 12 numbers, a 4x3 matrix for row vectors.
_MATRIX_NUMBERS = 12
_SAME_PLACE = 1e-3

# By (object id, which build item of that object).
AssembleItems = dict[tuple[str, int], Matrix]


def _matrix(text: str) -> Matrix | None:
    words = text.split()

    if len(words) != _MATRIX_NUMBERS:
        return None

    try:
        values = np.array([float(word) for word in words])
    except ValueError:
        return None

    matrix = np.eye(4)
    matrix[:, :3] = values.reshape(4, 3)

    # A part squashed to nothing is no position.
    if not np.isfinite(matrix).all() or abs(np.linalg.det(matrix)) < 1e-9:
        return None

    return matrix


def read_assemble_items(archive: Archive, limits: ParseLimits) -> AssembleItems:
    """Where OrcaSlicer's assembly view puts each object. Anything doubtful is left out.

    ASSUMPTION(orca-assembly): ``<assemble_item object_id instance_id transform>`` in the model
    settings, with a transform that places the object like a build item does. Nothing else in a
    file is read as an assembly position.
    """
    if MODEL_SETTINGS not in archive:
        return {}

    found: AssembleItems = {}
    seen: Counter[tuple[str, int]] = Counter()

    def start(tag: str, attributes: dict[str, str]) -> None:
        if tag != "assemble_item" or len(seen) >= limits.max_placed_components:
            return

        instance = attributes.get("instance_id", "")

        if not (instance.isdecimal() and len(instance) <= 6):
            return

        key = (attributes.get("object_id", ""), int(instance))
        seen[key] += 1
        matrix = _matrix(attributes.get("transform", ""))

        if matrix is not None:
            found[key] = matrix

    try:
        with archive.open(MODEL_SETTINGS) as source:
            stream_xml(source, XmlBudget(limits), start)
    except ParseRefused:
        return {}

    return {key: matrix for key, matrix in found.items() if seen[key] == 1}


def _assembled_by_group(assembly: Assembly, items: AssembleItems) -> dict[int, Matrix]:
    """Per build item, where it sits in the assembled model."""
    targets = Counter(object_id for _, object_id in set(assembly.item_keys))
    instance_numbers: Counter[str] = Counter()
    placements = {one.group: one.placement for one in assembly.instances}
    found: dict[int, Matrix] = {}

    for group, (_, object_id) in enumerate(assembly.item_keys):
        number = instance_numbers[object_id]
        instance_numbers[object_id] += 1
        matrix = items.get((object_id, number))

        # An id shared by several parts doesn't say which of them is meant.
        if matrix is None or targets[object_id] > 1 or group not in placements:
            continue

        # The slicer may fill in the place on the plate, which says nothing about assembling.
        if not np.allclose(matrix, placements[group], rtol=0, atol=_SAME_PLACE):
            found[group] = matrix

    return found


def _colour_of_slot(slot: str, colours: Sequence[str | None]) -> str | None:
    if not slot.isdecimal() or not 0 < int(slot) <= len(colours):
        return None

    return colours[int(slot) - 1]


def _shape_colour(
    object_id: str, part_id: str, layout: ModelSettings, project: ProjectSettings
) -> str | None:
    """The filament the file gives this shape. Paint on it does not change its main colour."""
    of_part = layout.part_settings.get((object_id, part_id), {}).get(EXTRUDER, "0")
    of_object = layout.object_settings.get(object_id, {}).get(EXTRUDER, "1")
    # "0" means "as the object"; an object without a slot of its own is printed with the first.
    slot = of_part if of_part != "0" else of_object

    return _colour_of_slot("1" if slot == "0" else slot, project.colours)


def _plate_colour(plate: ParsedPlate) -> str | None:
    """The main colour of a plate: of its filament with the most grams.

    None when the file doesn't say which one that is.
    """
    channels = [channel for channel in plate.channels if channel.grams != 0]

    if channels:
        known_grams = [channel.grams for channel in channels if channel.grams is not None]

        if len(channels) == 1:
            return channels[0].colour_hex

        if len(known_grams) < len(channels):
            return None

        return channels[known_grams.index(max(known_grams))].colour_hex

    used = [filament for filament in plate.filaments if filament.is_used]

    return used[0].colour_hex if len(used) == 1 else None


def column_major(matrix: Matrix) -> list[float]:
    # Our matrices are for row vectors, so reading them row by row is glTF's column by column.
    return [float(value) for value in matrix.reshape(-1)]


def node_extras(instance: Instance, matrix: Matrix | None) -> dict[str, Any]:
    """What the preview node says about its shape; ``matrix`` is the node's own, if it has one."""
    label = instance.label

    if label.object_key is None:
        return {}

    assembled = label.assembled

    # The assembled matrix takes the place of the node's own, which is none for placed corners.
    if assembled is not None and matrix is None:
        if np.linalg.matrix_rank(instance.placement) < 4:
            assembled = None
        else:
            assembled = np.linalg.inv(instance.placement) @ assembled

    extras: dict[str, Any] = {
        "object_key": label.object_key,
        "plate": label.plate,
        "copy": label.copy,
        "shape": label.shape,
        "assembled": None if assembled is None else column_major(assembled),
    }

    if label.colours:
        extras["colours"] = {origin: list(found) for origin, found in label.colours.items()}

    return extras


def label_shapes(
    archive: Archive,
    limits: ParseLimits,
    assembly: Assembly,
    object_keys: Mapping[int, str],
    plate_of: Mapping[int, str],
    layout: ModelSettings,
    project: ProjectSettings,
    plates: Sequence[ParsedPlate],
) -> list[Instance]:
    """The instances with their labels. The mappings are by build item."""
    assembled = _assembled_by_group(assembly, read_assemble_items(archive, limits))
    plate_colours = {plate.slicer_plate_id: _plate_colour(plate) for plate in plates}
    copies: Counter[str] = Counter()
    copy_of: dict[int, int] = {}

    for group, key in sorted(object_keys.items()):
        copy_of[group] = copies[key]
        copies[key] += 1

    shapes_in_group: Counter[int] = Counter()
    labelled = []

    for instance in assembly.instances:
        group = instance.group
        plate = plate_of.get(group)
        object_id = assembly.item_keys[group][1]
        sources = {
            "file_shape": _shape_colour(object_id, instance.part_id, layout, project),
            "file_plate": plate_colours.get(plate) if plate is not None else None,
        }
        label = ShapeLabel(
            object_key=object_keys.get(group),
            plate=plate,
            copy=copy_of.get(group, 0),
            shape=shapes_in_group[group],
            assembled=assembled.get(group),
            colours={origin: (colour,) for origin, colour in sources.items() if colour},
        )
        shapes_in_group[group] += 1
        labelled.append(replace(instance, label=label))

    return labelled

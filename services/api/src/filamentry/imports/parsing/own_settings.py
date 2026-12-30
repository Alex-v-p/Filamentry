"""What a 3MF sets on its objects only: paint, layer heights, settings and extra shapes."""

from collections.abc import Mapping
from dataclasses import dataclass, field

import numpy as np

from filamentry.imports.parsing.assembly import Assembly
from filamentry.imports.parsing.config3mf import PART_KIND, ModelSettings
from filamentry.imports.parsing.fingerprint import paint_fingerprint, shape_fingerprint
from filamentry.imports.parsing.geometry import GroupShape
from filamentry.imports.parsing.model3mf import COLOURS, SUPPORTS, ModelObject
from filamentry.imports.parsing.objects import Item
from filamentry.imports.parsing.orca_names import EXTRUDER
from filamentry.imports.parsing.plate_settings import NONE, named_settings
from filamentry.imports.parsing.scene import place


@dataclass
class OwnSettings:
    """What the package sets on its objects, by object id."""

    layout: ModelSettings
    # By the place of the object in the file, from 1.
    profiles: dict[int, str] | None
    ranges: dict[int, str] | None
    numbers: dict[str, int] = field(default_factory=dict)
    # The filament slots in the paint of each object.
    painted_slots: dict[str, set[int]] = field(default_factory=dict)

    def profile(self, object_id: str) -> str | None:
        if self.profiles is None:
            return None

        return self.profiles.get(self.numbers.get(object_id, 0), NONE)


def placed_items(assembly: Assembly, groups: dict[int, GroupShape], own: OwnSettings) -> list[Item]:
    items = []

    for number, (key, name) in enumerate(zip(assembly.item_keys, assembly.item_names, strict=True)):
        shape = groups.get(number)

        if shape is None:
            continue

        members = assembly.item_members[number]
        items.append(
            Item(
                key[1],
                name,
                shape,
                target=f"{key[0]}#{key[1]}",
                painted_supports=_painted(members, SUPPORTS),
                painted_colours=_painted(members, COLOURS),
                height_profile=own.profile(key[1]),
                settings=own.layout.object_settings.get(key[1], {}),
                extras=_extras(assembly, number, key[1], own.layout),
            )
        )

    return items


def _painted(members: list[ModelObject], kind: str) -> str:
    painted = [
        (
            member.mesh,
            np.frombuffer(paint.triangles, dtype=np.int32),
            np.frombuffer(paint.strokes, dtype=np.uint64),
        )
        for member in members
        if member.mesh is not None and (paint := member.painted.get(kind)) is not None
    ]

    return paint_fingerprint(painted) or NONE


def _extras(
    assembly: Assembly, number: int, object_id: str, layout: ModelSettings
) -> dict[str, str]:
    """Extra shapes that change settings, and settings of one part of the object."""
    shapes = assembly.item_extras[number]
    parts = {
        part_id: settings
        for (owner_id, part_id), settings in layout.part_settings.items()
        if owner_id == object_id
    }
    found: list[str] = []

    for part_id in {**parts, **shapes}:
        settings = parts.get(part_id, {})
        described = [f"{key}={value}" for key, value in sorted(named_settings(settings).items())]

        if part_id in shapes:
            mesh, local = shapes[part_id]
            shape = shape_fingerprint([(mesh, local)], np.eye(4), None)
            lower = place(mesh.vertices, local).min(axis=0).round(2) + 0.0
            described = [settings.get(PART_KIND, ""), shape, str(lower.tolist()), *described]

        if described:
            found.append(" ".join(described))

    return {f"part {place}": text for place, text in enumerate(sorted(found), start=1)}


def slots_in_paint(assembly: Assembly) -> dict[str, set[int]]:
    """By object id, the filament slots that the object is painted with."""
    slots: dict[str, set[int]] = {}

    for number, (_, object_id) in enumerate(assembly.item_keys):
        for member in assembly.item_members[number]:
            if (paint := member.painted.get(COLOURS)) is not None:
                slots.setdefault(object_id, set()).update(paint.slots)

    return slots


def used_slots(
    layout: ModelSettings, object_ids: set[str], painted: Mapping[str, set[int]]
) -> set[int]:
    """An object without a slot of its own is printed with the first one, except for its paint."""
    slots = set().union(*(painted.get(object_id, set()) for object_id in object_ids))

    for object_id in object_ids:
        of_parts = [
            settings[EXTRUDER]
            for (owner_id, _), settings in layout.part_settings.items()
            if owner_id == object_id and settings.get(EXTRUDER, "0") != "0"
        ]
        of_object = layout.object_settings.get(object_id, {}).get(EXTRUDER, "1")
        slots |= {int(slot) for slot in (*of_parts, of_object) if slot.isdecimal()}

    return {slot for slot in slots if slot} or {1}


def object_numbers(assembly: Assembly) -> dict[str, int]:
    """The slicer numbers the objects of its layer heights by their place in the file, from 1."""
    object_ids = dict.fromkeys(object_id for _, object_id in assembly.item_keys)

    return {object_id: number for number, object_id in enumerate(object_ids, start=1)}

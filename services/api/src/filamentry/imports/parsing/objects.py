"""Groups a file's build items into separately printed objects, for proposing parts."""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from filamentry.imports.parsing.geometry import GroupShape
from filamentry.imports.parsing.plate_settings import overrides
from filamentry.imports.parsing.types import (
    ParsedObject,
    ParsedPlacement,
    ParsedPlateObject,
    ParsedVector,
)

_SHAPE_SUFFIX = 8


@dataclass(frozen=True)
class Item:
    """One thing placed by the file: a build item, or an object a sliced export only names."""

    object_id: str
    name: str | None
    shape: GroupShape | None = None
    # What the id points to, when two parts of a file can share the id.
    target: str | None = None
    # What is set on this object only; None where the file can't say it.
    painted_supports: str | None = None
    painted_colours: str | None = None
    height_profile: str | None = None
    settings: Mapping[str, object] | None = None
    # Shapes and parts inside it that change settings, as text to compare.
    extras: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Objects:
    objects: tuple[ParsedObject, ...] = ()
    # The object key of every item, in the order given.
    keys: tuple[str, ...] = ()
    items: tuple[Item, ...] = ()
    # The numbers of the items per object id, one per instance.
    numbers_by_id: dict[str, list[int]] = field(default_factory=dict)

    def number_of(self, object_id: str, instance: int) -> int | None:
        numbers = self.numbers_by_id.get(object_id)

        if not numbers:
            return None

        return numbers[instance] if 0 <= instance < len(numbers) else numbers[0]

    def on_plate(
        self, numbers: Sequence[int], of_plate: Mapping[str, str]
    ) -> tuple[tuple[ParsedPlateObject, ...], tuple[str, ...]]:
        """The copies per object on a plate, and the names of those objects."""
        names = {item.key: item.name for item in self.objects}
        # Objects of one shape with other settings are entries of their own.
        entries: dict[str, ParsedPlateObject] = {}
        placed: dict[str, Counter[tuple[ParsedVector, ParsedVector]]] = {}
        copies: Counter[str] = Counter()

        for number in numbers:
            item = self.items[number]
            entry = _plate_object(self.keys[number], item, of_plate)
            identity = entry.model_dump_json()
            entries.setdefault(identity, entry)
            copies[identity] += 1

            if item.shape is not None:
                where = placed.setdefault(identity, Counter())
                where[(item.shape.scale, item.shape.down)] += 1

        plate_objects = tuple(
            entry.model_copy(
                update={
                    "copies": copies[identity],
                    "placements": tuple(
                        ParsedPlacement(copies=number, scale=scale, down=down)
                        for (scale, down), number in placed.get(identity, Counter()).items()
                    ),
                }
            )
            for identity, entry in entries.items()
        )
        keys = dict.fromkeys(entry.key for entry in plate_objects)

        return plate_objects, tuple(name for key in keys if (name := names.get(key)))


def _plate_object(key: str, item: Item, of_plate: Mapping[str, str]) -> ParsedPlateObject:
    settings = None

    if item.settings is not None:
        settings = {**overrides(item.settings, of_plate), **item.extras}

    return ParsedPlateObject(
        key=key,
        copies=1,
        painted_supports=item.painted_supports,
        painted_colours=item.painted_colours,
        height_profile=item.height_profile,
        settings=settings,
    )


def _identity(item: Item) -> tuple[str | None, str | None]:
    if item.shape is not None:
        return item.name, item.shape.fingerprint

    # Without a shape, unnamed objects can only be told apart by their id.
    return item.name, None if item.name else item.target or item.object_id


def group_objects(items: list[Item]) -> Objects:
    identities = [_identity(item) for item in items]
    # The first shape of a name in file order keeps the plain name as its key.
    first_shapes: dict[str, str | None] = {}

    for name, shape_id in identities:
        if name is not None:
            first_shapes.setdefault(name, shape_id)

    keys: list[str] = []
    objects: dict[str, ParsedObject] = {}
    numbers_by_id: dict[str, list[int]] = {}

    for number, (item, (name, shape_id)) in enumerate(zip(items, identities, strict=True)):
        if name is None:
            key = (shape_id or item.object_id)[: _SHAPE_SUFFIX * 2]
        elif shape_id != first_shapes[name]:
            key = f"{name}#{(shape_id or item.object_id)[:_SHAPE_SUFFIX]}"
        else:
            key = name

        keys.append(key)
        numbers_by_id.setdefault(item.object_id, []).append(number)

        if key not in objects:
            objects[key] = _parsed_object(key, item)

    # A plate that names an id shared by several parts cannot be matched, so it stays unassigned.
    targets: dict[str, set[str | None]] = {}

    for item in items:
        targets.setdefault(item.object_id, set()).add(item.target)

    for object_id, found in targets.items():
        if len(found) > 1:
            del numbers_by_id[object_id]

    return Objects(tuple(objects.values()), tuple(keys), tuple(items), numbers_by_id)


def _parsed_object(key: str, item: Item) -> ParsedObject:
    if item.shape is None:
        return ParsedObject(key=key, name=item.name)

    size_x, size_y, size_z = item.shape.size

    return ParsedObject(
        key=key,
        name=item.name,
        fingerprint=item.shape.fingerprint,
        mesh_fingerprint=item.shape.mesh_fingerprint,
        scale=item.shape.scale,
        size_x=size_x,
        size_y=size_y,
        size_z=size_z,
        triangle_count=item.shape.triangle_count,
    )

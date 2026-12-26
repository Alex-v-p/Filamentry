"""Groups a file's build items into separately printed objects, for proposing parts."""

from collections import Counter
from dataclasses import dataclass, field

from filamentry.imports.parsing.geometry import GroupShape
from filamentry.imports.parsing.types import ParsedObject, ParsedPlateObject

_SHAPE_SUFFIX = 8


@dataclass(frozen=True)
class Item:
    """One thing placed by the file: a build item, or an object a sliced export only names."""

    object_id: str
    name: str | None
    shape: GroupShape | None = None
    # What the id points to, when two parts of a file can share the id.
    target: str | None = None


@dataclass(frozen=True)
class Objects:
    objects: tuple[ParsedObject, ...] = ()
    # The object key of every item, in the order given.
    keys: tuple[str, ...] = ()
    keys_by_id: dict[str, list[str]] = field(default_factory=dict)

    def key_of(self, object_id: str, instance: int) -> str | None:
        keys = self.keys_by_id.get(object_id)

        if not keys:
            return None

        return keys[instance] if 0 <= instance < len(keys) else keys[0]

    def on_plate(self, keys: list[str]) -> tuple[tuple[ParsedPlateObject, ...], tuple[str, ...]]:
        """The copies per object on a plate, and the names of those objects."""
        names = {item.key: item.name for item in self.objects}
        copies = Counter(keys)
        plate_objects = tuple(
            ParsedPlateObject(key=key, copies=number) for key, number in copies.items()
        )

        return plate_objects, tuple(name for key in copies if (name := names.get(key)))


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
    keys_by_id: dict[str, list[str]] = {}

    for item, (name, shape_id) in zip(items, identities, strict=True):
        if name is None:
            key = (shape_id or item.object_id)[: _SHAPE_SUFFIX * 2]
        elif shape_id != first_shapes[name]:
            key = f"{name}#{(shape_id or item.object_id)[:_SHAPE_SUFFIX]}"
        else:
            key = name

        keys.append(key)
        keys_by_id.setdefault(item.object_id, []).append(key)

        if key not in objects:
            objects[key] = _parsed_object(key, item)

    # A plate that names an id shared by several parts cannot be matched, so it stays unassigned.
    targets: dict[str, set[str | None]] = {}

    for item in items:
        targets.setdefault(item.object_id, set()).add(item.target)

    for object_id, found in targets.items():
        if len(found) > 1:
            del keys_by_id[object_id]

    return Objects(tuple(objects.values()), tuple(keys), keys_by_id)


def _parsed_object(key: str, item: Item) -> ParsedObject:
    if item.shape is None:
        return ParsedObject(key=key, name=item.name)

    size_x, size_y, size_z = item.shape.size

    return ParsedObject(
        key=key,
        name=item.name,
        fingerprint=item.shape.fingerprint,
        size_x=size_x,
        size_y=size_y,
        size_z=size_z,
        triangle_count=item.shape.triangle_count,
    )

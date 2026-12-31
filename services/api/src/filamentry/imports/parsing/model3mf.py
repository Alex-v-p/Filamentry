"""The 3MF model parts: objects, their components and the build items.

Slicers put meshes in separate parts (``3D/Objects/*.model``) that the root part refers to with
``p:path``, and two parts may use the same object id, so objects are keyed by (part, id).
"""

import hashlib
import posixpath
from array import array
from dataclasses import dataclass, field
from functools import lru_cache
from urllib.parse import unquote

import numpy as np

from filamentry.imports.parsing.archive import Archive
from filamentry.imports.parsing.orca_names import PAINTED_COLOURS, PAINTED_SUPPORTS
from filamentry.imports.parsing.safe_xml import XmlBudget, local_name, stream_xml
from filamentry.imports.parsing.scene import Matrix, Mesh, TooComplex, build_mesh, damaged_mesh
from filamentry.imports.parsing.types import ParseRefused
from filamentry.imports.parsing.values import TEXT_LENGTH, clean_text

ObjectKey = tuple[str, str]  # (part name, object id)

_UNITS = {
    "micron": "um",
    "millimeter": "mm",
    "centimeter": "cm",
    "inch": "inch",
    "foot": "ft",
    "meter": "m",
}


@dataclass(frozen=True, eq=False)
class Reference:
    target: ObjectKey
    transform: Matrix


@dataclass(eq=False)
class Paint:
    """Which triangles are painted, and with what: a hash of the slicer's own text."""

    triangles: array[int] = field(default_factory=lambda: array("i"))
    strokes: array[int] = field(default_factory=lambda: array("Q"))
    # The filament slots in the strokes, for painted colours only.
    slots: set[int] = field(default_factory=set)


@dataclass(eq=False)
class ModelObject:
    name: str | None
    mesh: Mesh | None = None
    components: list[Reference] = field(default_factory=list)
    # Painted triangles, per kind of paint.
    painted: dict[str, Paint] = field(default_factory=dict)


@dataclass(eq=False)
class Model:
    unit: str | None = None
    metadata: dict[str, str] = field(default_factory=dict)  # of the root part
    objects: dict[ObjectKey, ModelObject] = field(default_factory=dict)
    items: list[Reference] = field(default_factory=list)


SUPPORTS = "supports"
COLOURS = "colours"
PAINT_ATTRIBUTES = {SUPPORTS: PAINTED_SUPPORTS, COLOURS: PAINTED_COLOURS}


@lru_cache(maxsize=4096)
def _stroke_number(stroke: str) -> int:
    return int.from_bytes(hashlib.blake2b(stroke.encode(), digest_size=8).digest())


@lru_cache(maxsize=4096)
def painted_slots(stroke: str) -> frozenset[int]:
    """The filament slots in the paint of one triangle.

    ASSUMPTION(paint-slots): OrcaSlicer writes a triangle as PrusaSlicer does, not checked with a
    real file. The hexadecimal digits are read from the last to the first. The two low bits of a
    digit say in how many pieces the triangle is split; the digits of the pieces follow. When they
    are 0, the high bits are the slot, and 3 means that it is the next digit plus 3. Slot 0 isn't
    painted.
    """
    try:
        digits = iter([int(digit, 16) for digit in reversed(stroke)])
    except ValueError:
        return frozenset()

    slots = set()

    for digit in digits:
        if digit & 0b11:
            continue

        slot = digit >> 2

        if slot == 3:
            more = next(digits, 0)

            # Fifteen says that another digit has the rest.
            while more == 15:
                slot += more
                more = next(digits, 0)

            slot += more

        slots.add(slot)

    return frozenset(slots - {0})


def resolve_part(archive: Archive, source_part: str, target: str) -> str:
    """Prefer a literal archive name, then try the target as a URI relative to its part."""
    name = _member_name(source_part, target)
    if name not in archive and "%" in target:
        return _member_name(source_part, unquote(target))

    return name


def _member_name(source_part: str, target: str) -> str:
    """A reference inside the archive as a member name. Anything that leads outside is refused."""
    if ":" in target or "\\" in target:
        raise ParseRefused("external_reference", "The file refers to something outside itself.")

    if not target.startswith("/"):
        target = posixpath.join(posixpath.dirname(source_part), target)

    name = posixpath.normpath(target.lstrip("/"))

    if name == ".." or name.startswith("../"):
        raise ParseRefused("external_reference", "The file refers to something outside itself.")

    return name


def _transform(text: str | None) -> Matrix:
    matrix = np.eye(4)

    if text is None:
        return matrix

    try:
        values = np.array([float(word) for word in text.split()[:13]])
    except ValueError:
        raise damaged_mesh() from None

    if values.shape != (12,) or not np.isfinite(values).all():
        raise damaged_mesh()

    matrix[:, :3] = values.reshape(4, 3)

    return matrix


class _PartReader:
    """Collects one model part while it streams past."""

    def __init__(
        self, archive: Archive, part: str, model: Model, is_root: bool, triangle_budget: list[int]
    ) -> None:
        self.archive = archive
        self.part = part
        self.model = model
        self.is_root = is_root
        self.triangle_budget = triangle_budget  # one remaining count, shared by all parts
        self.current: ModelObject | None = None
        self.coordinates = array("d")
        self.indices = array("i")
        self.metadata_name: str | None = None
        self.metadata_text: list[str] = []
        self.metadata_length = 0

    def start(self, tag: str, attributes: dict[str, str]) -> None:
        # Vertices and triangles first: they are nearly every element of a large file.
        if tag == "vertex":
            self._vertex(attributes)
        elif tag == "triangle":
            self._triangle(attributes)
        elif tag == "object":
            self._object(attributes)
        elif tag == "component" and self.current is not None:
            self.current.components.append(self._reference(attributes))
        elif tag == "item" and self.is_root:
            # Only the root part's build section places objects.
            self.model.items.append(self._reference(attributes))
        elif tag == "model" and self.is_root:
            self.model.unit = _UNITS.get(attributes.get("unit", "millimeter"))
        elif tag == "metadata" and self.is_root and self.current is None:
            self.metadata_name = attributes.get("name")
            self.metadata_text = []
            self.metadata_length = 0

    def end(self, tag: str) -> None:
        if tag == "object" and self.current is not None:
            if self.indices:
                self.current.mesh = build_mesh(
                    np.frombuffer(self.coordinates, dtype=np.float64),
                    np.frombuffer(self.indices, dtype=np.int32),
                )

            self.current = None
            self.coordinates = array("d")
            self.indices = array("i")
        elif tag == "metadata" and self.metadata_name is not None:
            value = clean_text("".join(self.metadata_text), TEXT_LENGTH)
            name = self.metadata_name[:64]

            if value is not None and len(self.model.metadata) < 64:
                self.model.metadata[name] = value

            self.metadata_name = None

    def text(self, data: str) -> None:
        if self.metadata_name is not None and self.metadata_length < TEXT_LENGTH:
            self.metadata_text.append(data[:TEXT_LENGTH])
            self.metadata_length += len(data)

    def _object(self, attributes: dict[str, str]) -> None:
        key = (self.part, attributes.get("id", ""))

        if key in self.model.objects:
            raise ParseRefused("damaged_model", "The model is damaged: two objects share an id.")

        self.current = ModelObject(clean_text(attributes.get("name")))
        self.model.objects[key] = self.current

    def _vertex(self, attributes: dict[str, str]) -> None:
        try:
            self.coordinates.extend(
                (float(attributes["x"]), float(attributes["y"]), float(attributes["z"]))
            )
        except KeyError, ValueError:
            raise damaged_mesh() from None

        # A closed mesh has fewer corners than triangles; this only stops a corner flood.
        if len(self.coordinates) > 9 * self.triangle_budget[0] + 9000:
            raise TooComplex

    def _triangle(self, attributes: dict[str, str]) -> None:
        try:
            self.indices.extend(
                (int(attributes["v1"]), int(attributes["v2"]), int(attributes["v3"]))
            )
        except KeyError, ValueError, OverflowError:
            raise damaged_mesh() from None

        self.triangle_budget[0] -= 1

        if self.triangle_budget[0] < 0:
            raise TooComplex

        # Hardly any triangle has more than its corners, so this costs nearly nothing.
        if len(attributes) > 3 and self.current is not None:
            self._paint(self.current, attributes)

    def _paint(self, painted: ModelObject, attributes: dict[str, str]) -> None:
        for kind, names in PAINT_ATTRIBUTES.items():
            stroke = next((attributes[name] for name in names if attributes.get(name)), None)

            if stroke is None:
                continue

            paint = painted.painted.setdefault(kind, Paint())
            paint.triangles.append(len(self.indices) // 3 - 1)
            paint.strokes.append(_stroke_number(stroke))

            if kind == COLOURS:
                paint.slots |= painted_slots(stroke)

    def _reference(self, attributes: dict[str, str]) -> Reference:
        part = self.part

        for name, value in attributes.items():
            if local_name(name) == "path":
                part = resolve_part(self.archive, self.part, value)

        return Reference(
            (part, attributes.get("objectid", "")), _transform(attributes.get("transform"))
        )


def read_model(
    archive: Archive, root_part: str, budget: XmlBudget, max_unique_triangles: int
) -> Model:
    """Reads the root part and every part it refers to, however indirectly."""
    model = Model()
    triangle_budget = [max_unique_triangles]
    pending = [root_part]
    loaded: set[str] = set()

    while pending:
        part = pending.pop()

        if part in loaded:
            continue

        if part not in archive:
            raise ParseRefused("missing_part", "The model is damaged: a part of it is missing.")

        loaded.add(part)
        reader = _PartReader(archive, part, model, part == root_part, triangle_budget)
        first_object = len(model.objects)

        with archive.open(part) as source:
            stream_xml(source, budget, reader.start, reader.end, reader.text)

        new_objects = list(model.objects.values())[first_object:]
        references = [reference for item in new_objects for reference in item.components]

        if part == root_part:
            references += model.items

        # A fixed order, so that reading the same file again gives the same result.
        pending.extend(dict.fromkeys(reference.target[0] for reference in references))

    return model

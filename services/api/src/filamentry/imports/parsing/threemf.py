"""Reads a 3MF package: meshes, plate layout, slice results and embedded pictures."""

import re
from dataclasses import dataclass, field

import numpy as np

from filamentry.imports.parsing.archive import Archive
from filamentry.imports.parsing.assembly import Assembly, assemble
from filamentry.imports.parsing.config3mf import (
    MAX_PLATES,
    PART_KIND,
    ModelSettings,
    ProjectSettings,
    SliceInfo,
    read_model_settings,
    read_project_settings,
    read_slice_info,
)
from filamentry.imports.parsing.container import container_of_3mf, is_plate_file
from filamentry.imports.parsing.fingerprint import paint_fingerprint, shape_fingerprint
from filamentry.imports.parsing.gcode import GcodeSummary, read_gcode
from filamentry.imports.parsing.geometry import GroupShape, describe_geometry, measure_groups
from filamentry.imports.parsing.model3mf import (
    COLOURS,
    SUPPORTS,
    Model,
    ModelObject,
    read_model,
    resolve_part,
)
from filamentry.imports.parsing.moments import save_date
from filamentry.imports.parsing.objects import Item, Objects, group_objects
from filamentry.imports.parsing.orca_names import EXTRUDER
from filamentry.imports.parsing.plate_settings import (
    NONE,
    named_settings,
    read_height_profiles,
    read_height_ranges,
)
from filamentry.imports.parsing.plates import PlateSources, build_plate
from filamentry.imports.parsing.safe_xml import XmlBudget, stream_xml
from filamentry.imports.parsing.scene import Instance, TooComplex, place
from filamentry.imports.parsing.thumbnail import MAX_SOURCE_BYTES
from filamentry.imports.parsing.types import (
    ImportKind,
    ParsedFile,
    ParseLimits,
    ParseProblem,
    ParseRefused,
)

_DEFAULT_ROOT = "3D/3dmodel.model"
_RELATIONSHIPS = "_rels/.rels"
_PLATE_GCODE = re.compile(r"Metadata/plate_(\d{1,4})\.gcode")
# A part that can't be unpacked. Its commands, if any, stay unknown.
_DAMAGED = frozenset({"damaged_file"})
_METADATA_NAMES = {
    "Title": "title",
    "Designer": "designer",
    "License": "licence",
    "LicenseTerms": "licence",  # the name in the 3MF core specification
    "Description": "description",
}

TOO_COMPLEX = ParseProblem(
    code="too_complex_to_preview",
    message="The model is too complex to measure or preview. The file itself is kept.",
)


@dataclass
class ThreeMf:
    """The parsed file and what is still needed to draw it."""

    parsed: ParsedFile
    instances: list[Instance] = field(default_factory=list)
    thumbnails: list[bytes] = field(default_factory=list)


THUMBNAIL_SKIPPED = ParseProblem(
    code="thumbnail_skipped", message="The picture inside the file could not be used."
)


def _relationships(archive: Archive, budget: XmlBudget) -> tuple[str, str | None, bool]:
    """The root model part and the package thumbnail, as named by ``_rels/.rels``.

    The flag says that a thumbnail was named but cannot be used.
    """
    root = None
    thumbnail = None
    unusable = False

    def start(tag: str, attributes: dict[str, str]) -> None:
        nonlocal root, thumbnail, unusable

        if tag != "Relationship" or attributes.get("TargetMode") == "External":
            return

        kind = attributes.get("Type", "")

        if kind.endswith("/3dmodel") and root is None:
            root = resolve_part("", attributes.get("Target", ""))
        elif kind.endswith("/metadata/thumbnail"):
            try:
                thumbnail = resolve_part("", attributes.get("Target", ""))
            except ParseRefused:
                unusable = True

    if _RELATIONSHIPS in archive:
        with archive.open(_RELATIONSHIPS) as source:
            stream_xml(source, budget, start)

    return root or _DEFAULT_ROOT, thumbnail, unusable


def _gcode_members(archive: Archive, layout: ModelSettings) -> dict[str, str]:
    """Plate id to G-code member, by the layout's own reference first."""
    members: dict[str, str] = {}

    for plate in layout.plates:
        if plate.gcode_file:
            name = resolve_part("", plate.gcode_file)

            if name in archive:
                members[plate.plate_id] = name

    for name in archive.names():
        match = _PLATE_GCODE.fullmatch(name)

        if match and name not in members.values() and len(members) < MAX_PLATES:
            members.setdefault(match.group(1), name)

    return members


def _read_gcode_members(
    archive: Archive, members: dict[str, str], limits: ParseLimits
) -> dict[str, GcodeSummary]:
    return {plate_id: _read_plate_file(archive, name, limits) for plate_id, name in members.items()}


def _read_plate_file(archive: Archive, name: str, limits: ParseLimits) -> GcodeSummary:
    """A plate file that can't be unpacked says nothing, but may well hold commands."""
    try:
        with archive.open(name) as source:
            return read_gcode(source, limits.max_comment_bytes)
    except ParseRefused as refused:
        # The limits that protect the reader hold for the whole file.
        if refused.code not in _DAMAGED:
            raise

        return GcodeSummary(is_cut_off=True)


def _has_sliced_plate(
    archive: Archive, read: dict[str, GcodeSummary], members: dict[str, str], limits: ParseLimits
) -> bool:
    if any(summary.is_sliced for summary in read.values()):
        return True

    others = [name for name in archive.names() if is_plate_file(name)]

    return any(
        _read_plate_file(archive, name, limits).is_sliced
        for name in others
        if name not in members.values()
    )


def _plate_sources(
    layout: ModelSettings, info: SliceInfo, gcodes: dict[str, GcodeSummary]
) -> dict[str, PlateSources]:
    """One record per plate id, matched by the id itself and never by position."""
    sources: dict[str, PlateSources] = {}

    def of(plate_id: str) -> PlateSources:
        return sources.setdefault(plate_id, PlateSources(plate_id))

    for plate in layout.plates:
        of(plate.plate_id).layout = plate

    for entry in info.entries:
        of(entry.plate_id).entry = entry

    for plate_id, gcode in gcodes.items():
        of(plate_id).gcode = gcode

    return sources


@dataclass
class _OwnSettings:
    """What the package sets on its objects, by object id."""

    layout: ModelSettings
    # By the place of the object in the file, from 1.
    profiles: dict[int, str]
    ranges: dict[int, str]
    numbers: dict[str, int] = field(default_factory=dict)

    def profile(self, object_id: str) -> str:
        return self.profiles.get(self.numbers.get(object_id, 0), NONE)


def _items(assembly: Assembly, groups: dict[int, GroupShape], own: _OwnSettings) -> list[Item]:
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


def _used_slots(layout: ModelSettings, object_ids: set[str]) -> set[int]:
    """An object without a slot of its own is printed with the first one."""
    slots = set()

    for object_id in object_ids:
        of_parts = [
            settings[EXTRUDER]
            for (owner_id, _), settings in layout.part_settings.items()
            if owner_id == object_id and settings.get(EXTRUDER, "0") != "0"
        ]
        of_object = layout.object_settings.get(object_id, {}).get(EXTRUDER, "1")
        slots |= {int(slot) for slot in (*of_parts, of_object) if slot.isdecimal()}

    return {slot for slot in slots if slot} or {1}


def _assign_objects(
    sources: dict[str, PlateSources], items: list[Item], own: _OwnSettings, has_settings: bool
) -> Objects:
    """Puts the items on the plates, from the layout or else from the slice results."""
    named_only: list[Item] = []
    from_layout = {
        plate_id: source.layout.instances
        for plate_id, source in sources.items()
        if source.layout and source.layout.instances
    }

    # A sliced export without meshes still names the objects on its plates.
    if not items:
        for source in sources.values():
            names = source.entry.object_names if source.entry else []
            named_only.extend(Item(name, name) for name in names if name)

        items = named_only

    objects = group_objects(items)

    for plate_id, source in sources.items():
        if named_only:
            names = source.entry.object_names if source.entry else []
            numbers = [objects.number_of(name, 0) for name in names if name]
            source.items = [number for number in numbers if number is not None]
        else:
            instances = from_layout.get(plate_id, [])
            numbers = [objects.number_of(*instance) for instance in instances]
            source.items = [number for number in numbers if number is not None]
            object_ids = {object_id for object_id, _ in instances}
            source.used_slots = _used_slots(own.layout, object_ids)

            if has_settings:
                ranges = {own.ranges.get(own.numbers.get(one, 0), "") for one in object_ids}
                source.height_ranges = " | ".join(sorted(ranges - {""})) or NONE

    return objects


def _metadata(model: Model | None) -> dict[str, str]:
    if model is None:
        return {}

    return {
        name: model.metadata[source]
        for source, name in _METADATA_NAMES.items()
        if source in model.metadata
    }


def _thumbnails(
    archive: Archive, declared: str | None, plate_ids: list[str]
) -> tuple[list[bytes], bool]:
    """Embedded pictures, best first, and whether one of them could not be unpacked.

    Whether a picture is usable is decided when it is decoded.
    """
    candidates = [declared, "Auxiliaries/.thumbnails/thumbnail_middle.png"]
    candidates += [f"Metadata/plate_{plate_id}.png" for plate_id in ["1", *plate_ids[:3]]]
    pictures = []
    skipped = False

    for name in dict.fromkeys(candidates):
        if not name or name not in archive:
            continue

        try:
            data = archive.read(name, MAX_SOURCE_BYTES)
        except ParseRefused as refused:
            # The limit on the whole file still holds; a damaged picture only loses the picture.
            if refused.code == "too_large_unpacked":
                raise

            skipped = True
            continue

        if data:
            pictures.append(data)

    return pictures, skipped


def _kind(has_mesh: bool, has_slicer_data: bool, has_slices: bool) -> ImportKind:
    if has_mesh:
        return ImportKind.PROJECT if has_slicer_data else ImportKind.PLAIN_MESH

    return ImportKind.SLICED_EXPORT if has_slices else ImportKind.UNKNOWN


def _object_numbers(assembly: Assembly) -> dict[str, int]:
    """The slicer numbers the objects of its layer heights by their place in the file, from 1."""
    object_ids = dict.fromkeys(object_id for _, object_id in assembly.item_keys)

    return {object_id: number for number, object_id in enumerate(object_ids, start=1)}


def _read_shapes(
    archive: Archive, root: str, layout: ModelSettings, budget: XmlBudget, limits: ParseLimits
) -> tuple[Model, Assembly, dict[int, GroupShape]]:
    model = read_model(archive, root, budget, limits.max_unique_triangles)
    assembly = assemble(model, layout.names, limits, root)

    return model, assembly, measure_groups(assembly.instances, model.unit)


def read_3mf(archive: Archive, limits: ParseLimits, file_name: str = "") -> ThreeMf:
    """``file_name`` only decides what the file is when it holds no sliced plate."""
    budget = XmlBudget(limits)
    root, declared_thumbnail, unusable_thumbnail = _relationships(archive, budget)
    layout = read_model_settings(archive, budget)
    info = read_slice_info(archive, budget)
    found_settings = read_project_settings(archive)
    settings = found_settings or ProjectSettings()
    members = _gcode_members(archive, layout)

    if root not in archive and not (layout.plates or info.entries or members):
        raise ParseRefused("unsupported_file", "This archive does not hold a 3D model or a slice.")

    problems: list[ParseProblem] = []
    model: Model | None = None
    assembly = Assembly([], [], [])
    groups: dict[int, GroupShape] = {}
    too_complex = False

    if root in archive:
        try:
            model, assembly, groups = _read_shapes(archive, root, layout, budget, limits)
        except TooComplex, MemoryError:
            too_complex = True
            problems.append(TOO_COMPLEX)

    instances = assembly.instances
    gcodes = _read_gcode_members(archive, members, limits)
    has_sliced_plate = _has_sliced_plate(archive, gcodes, members, limits)
    sources = _plate_sources(layout, info, gcodes)
    own = _OwnSettings(
        layout,
        read_height_profiles(archive),
        read_height_ranges(archive, budget),
        _object_numbers(assembly),
    )
    items = _items(assembly, groups, own)

    if too_complex:
        items = [Item(object_id, name) for object_id, name in layout.names.objects.items()]

    objects = _assign_objects(sources, items, own, found_settings is not None)
    plates = tuple(build_plate(source, settings, objects) for source in sources.values())
    geometry = describe_geometry(instances, groups, model.unit if model else None)

    has_slices = any(plate.has_slice for plate in plates)
    gcode = next((source.gcode for source in sources.values() if source.gcode), None)
    estimated = any(
        plate.total_grams is not None
        or plate.duration_s is not None
        or any(channel.grams is not None for channel in plate.channels)
        for plate in plates
    )
    slice_nozzle = next((e.nozzle_mm for e in info.entries if e.nozzle_mm), None)

    plate_ids = [plate.slicer_plate_id for plate in plates]
    thumbnails, skipped_thumbnail = _thumbnails(archive, declared_thumbnail, plate_ids)
    thumbnails += [s.gcode.thumbnail for s in sources.values() if s.gcode and s.gcode.thumbnail]

    if unusable_thumbnail or skipped_thumbnail:
        problems.append(THUMBNAIL_SKIPPED)

    parsed = ParsedFile(
        kind=_kind(
            geometry is not None or too_complex,
            found_settings is not None or bool(layout.plates) or has_slices,
            has_slices,
        ),
        container=container_of_3mf(file_name, has_sliced_plate=has_sliced_plate),
        saved_at=save_date(model.metadata) if model else None,
        geometry=geometry,
        plates=plates,
        objects=objects.objects,
        printer_model=settings.printer_model or (gcode.printer_model if gcode else None),
        nozzle_mm=settings.nozzle_mm or slice_nozzle or (gcode.nozzle_mm if gcode else None),
        bed_type=settings.bed_type or (gcode.bed_type if gcode else None),
        layer_height_mm=settings.layer_height_mm or (gcode.layer_height_mm if gcode else None),
        authoring_tool=model.metadata.get("Application") if model else None,
        # A settings header alone does not mean that anything was estimated.
        estimate_tool=(info.tool or (gcode.tool if gcode else None)) if estimated else None,
        metadata=_metadata(model),
        problems=tuple(problems),
    )

    return ThreeMf(parsed, instances, thumbnails)

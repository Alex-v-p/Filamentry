"""Reads a 3MF package: meshes, plate layout, slice results and embedded pictures."""

import re
from dataclasses import dataclass, field

from filamentry.imports.parsing.archive import Archive
from filamentry.imports.parsing.assembly import Assembly, assemble
from filamentry.imports.parsing.config3mf import (
    MAX_PLATES,
    ModelSettings,
    ProjectSettings,
    SliceInfo,
    read_model_settings,
    read_project_settings,
    read_slice_info,
)
from filamentry.imports.parsing.gcode import GcodeSummary, read_gcode
from filamentry.imports.parsing.geometry import GroupShape, describe_geometry, measure_groups
from filamentry.imports.parsing.model3mf import Model, read_model, resolve_part
from filamentry.imports.parsing.objects import Item, Objects, group_objects
from filamentry.imports.parsing.plates import PlateSources, build_plate
from filamentry.imports.parsing.safe_xml import XmlBudget, stream_xml
from filamentry.imports.parsing.scene import Instance, TooComplex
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


def _read_gcode_members(archive: Archive, members: dict[str, str]) -> dict[str, GcodeSummary]:
    summaries = {}

    for plate_id, name in members.items():
        with archive.open(name) as source:
            summaries[plate_id] = read_gcode(source)

    return summaries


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


def _items(assembly: Assembly, groups: dict[int, GroupShape]) -> list[Item]:
    return [
        Item(key[1], name, shape, target=f"{key[0]}#{key[1]}")
        for number, (key, name) in enumerate(
            zip(assembly.item_keys, assembly.item_names, strict=True)
        )
        if (shape := groups.get(number)) is not None
    ]


def _assign_objects(sources: dict[str, PlateSources], items: list[Item]) -> Objects:
    """Puts object keys on the plates, from the layout or else from the slice results."""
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
            source.object_keys = [name for name in names if name]
        else:
            keys = (objects.key_of(*instance) for instance in from_layout.get(plate_id, []))
            source.object_keys = [key for key in keys if key]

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


def _read_shapes(
    archive: Archive, root: str, layout: ModelSettings, budget: XmlBudget, limits: ParseLimits
) -> tuple[Model, Assembly, dict[int, GroupShape]]:
    model = read_model(archive, root, budget, limits.max_unique_triangles)
    assembly = assemble(model, layout.names, limits, root)

    return model, assembly, measure_groups(assembly.instances, model.unit)


def read_3mf(archive: Archive, limits: ParseLimits) -> ThreeMf:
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
    sources = _plate_sources(layout, info, _read_gcode_members(archive, members))
    items = _items(assembly, groups)

    if too_complex:
        items = [Item(object_id, name) for object_id, name in layout.names.objects.items()]

    objects = _assign_objects(sources, items)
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

"""Synthetic files for the parser tests: Orca-style packages, G-code, STL and hostile input.

Geometry and estimates are invented. No G-code here moves anything that exists: the only
"commands" are homing lines used to check that commands are noticed and never interpreted.
"""

import io
import json
import math
import struct
import zipfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image

_CORE = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
_PRODUCTION = "http://schemas.microsoft.com/3dmanufacturing/production/2015/06"
_MODEL_TYPE = "http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"
_THUMBNAIL_TYPE = "http://schemas.openxmlformats.org/package/2006/relationships/metadata/thumbnail"
IDENTITY = "1 0 0 0 1 0 0 0 1 0 0 0"


def tetrahedron(size: float) -> str:
    points = [(0, 0, 0), (size, 0, 0), (0, size, 0), (0, 0, size)]
    faces = [(0, 2, 1), (0, 1, 3), (0, 3, 2), (1, 2, 3)]

    return mesh(points, faces)


def box(x: float, y: float, z: float) -> str:
    points = [(a, b, c) for a in (0, x) for b in (0, y) for c in (0, z)]
    faces = [
        (0, 1, 3),
        (0, 3, 2),
        (4, 6, 7),
        (4, 7, 5),
        (0, 4, 5),
        (0, 5, 1),
        (2, 3, 7),
        (2, 7, 6),
        (0, 2, 6),
        (0, 6, 4),
        (1, 5, 7),
        (1, 7, 3),
    ]

    return mesh(points, faces)


def holed_plate(hole: float, segments: int = 128) -> str:
    """A 100 x 100 x 20 plate with a round hole of the given diameter through its middle."""
    angles = [2 * math.pi * n / segments for n in range(segments)]
    inner = [(50 + hole / 2 * math.cos(a), 50 + hole / 2 * math.sin(a)) for a in angles]
    # The point where the same ray leaves the square.
    reach = [50 / max(abs(math.cos(a)), abs(math.sin(a))) for a in angles]
    outer = [
        (50 + r * math.cos(a), 50 + r * math.sin(a)) for r, a in zip(reach, angles, strict=True)
    ]
    points = [(x, y, z) for z in (0, 20) for ring in (inner, outer) for x, y in ring]
    faces = []

    for n in range(segments):
        m = (n + 1) % segments
        low_in, low_out, up_in, up_out = (ring * segments for ring in range(4))

        for a, b, c, d in (
            (up_in, up_out, up_out, up_in),
            (low_out, low_in, low_in, low_out),
            (low_in, up_in, up_in, low_in),
            (up_out, low_out, low_out, up_out),
        ):
            faces += [(a + n, b + n, c + m), (a + n, c + m, d + m)]

    return mesh(points, faces)


def placed_model(path: Path, resources: str, items: Sequence[tuple[int, str]]) -> Path:
    """A plain 3MF with one build item per (object id, transform)."""
    build = "".join(f'<item objectid="{i}" transform="{t}"/>' for i, t in items)

    return write_zip(path, {"3D/3dmodel.model": model_xml(resources, build)})


def mesh(points: Sequence[tuple[object, ...]], faces: Sequence[tuple[int, ...]]) -> str:
    vertices = "".join(f'<vertex x="{x}" y="{y}" z="{z}"/>' for x, y, z in points)
    triangles = "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in faces)

    return f"<mesh><vertices>{vertices}</vertices><triangles>{triangles}</triangles></mesh>"


def model_xml(resources: str, build: str = "", metadata: Mapping[str, str] | None = None) -> str:
    entries = "".join(
        f'<metadata name="{name}">{value}</metadata>' for name, value in (metadata or {}).items()
    )

    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<model unit="millimeter" xmlns="{_CORE}" xmlns:p="{_PRODUCTION}">'
        f"{entries}<resources>{resources}</resources><build>{build}</build></model>"
    )


def relationships(root: str = "/3D/3dmodel.model", thumbnail: str | None = None) -> str:
    entries = f'<Relationship Id="r1" Target="{root}" Type="{_MODEL_TYPE}"/>'

    if thumbnail:
        entries += f'<Relationship Id="r2" Target="{thumbnail}" Type="{_THUMBNAIL_TYPE}"/>'

    return (
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f"{entries}</Relationships>"
    )


def write_zip(path: Path, members: Mapping[str, str | bytes]) -> Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in members.items():
            archive.writestr(name, data)

    return path


def one_object_project(path: Path, extra: Mapping[str, str | bytes] | None = None) -> Path:
    resources = f'<object id="1">{tetrahedron(10)}</object>'
    members: dict[str, str | bytes] = {
        "_rels/.rels": relationships(),
        "3D/3dmodel.model": model_xml(resources, '<item objectid="1"/>'),
    }

    return write_zip(path, members | dict(extra or {}))


@dataclass
class SplitObject:
    """One object of a split project: its mesh lives in its own part under 3D/Objects."""

    name: str
    size: float
    copies: int = 1
    # Both sample parts may use id 1: objects are only unique together with their part.
    mesh_id: int = 1


@dataclass
class Plate:
    plate_id: str
    objects: list[int] = field(default_factory=list)  # indexes into the object list


def split_project(
    path: Path,
    objects: list[SplitObject],
    plates: list[Plate] | None = None,
    settings: Mapping[str, object] | None = None,
    extra: Mapping[str, str | bytes] | None = None,
) -> Path:
    """The layout of a saved Orca project: the root model only refers to the meshes."""
    members: dict[str, str | bytes] = {"_rels/.rels": relationships()}
    resources = []
    build = []
    layout = []
    instance_of: list[list[tuple[int, int]]] = []
    placed = 0

    for index, item in enumerate(objects):
        part = f"3D/Objects/object_{index + 1}.model"
        root_id = 100 + index
        members[part] = model_xml(f'<object id="{item.mesh_id}">{tetrahedron(item.size)}</object>')
        resources.append(
            f'<object id="{root_id}"><components><component p:path="/{part}" '
            f'objectid="{item.mesh_id}" transform="1 0 0 0 1 0 0 0 1 1 2 0"/>'
            "</components></object>"
        )
        layout.append(
            f'<object id="{root_id}"><metadata key="name" value="{item.name}"/>'
            f'<part id="{item.mesh_id}" subtype="normal_part">'
            f'<metadata key="name" value="{item.name}"/></part></object>'
        )
        instances = []

        for copy in range(item.copies):
            placed += 1
            offset = f"1 0 0 0 1 0 0 0 1 {placed * 50} 0 0"
            build.append(f'<item objectid="{root_id}" transform="{offset}"/>')
            instances.append((root_id, copy))

        instance_of.append(instances)

    for plate in plates or []:
        inside = "".join(
            f'<model_instance><metadata key="object_id" value="{object_id}"/>'
            f'<metadata key="instance_id" value="{copy}"/></model_instance>'
            for index in plate.objects
            for object_id, copy in instance_of[index]
        )
        layout.append(
            f'<plate><metadata key="plater_id" value="{plate.plate_id}"/>'
            f'<metadata key="gcode_file" value=""/>{inside}</plate>'
        )

    members["3D/3dmodel.model"] = model_xml(
        "".join(resources), "".join(build), {"Application": "OrcaSlicer-2.4.2"}
    )
    members["Metadata/model_settings.config"] = f"<config>{''.join(layout)}</config>"
    members["Metadata/project_settings.config"] = json.dumps(
        dict(settings or {"filament_type": ["PETG"], "filament_colour": ["#111111"]})
    )

    return write_zip(path, members | dict(extra or {}))


# Every compared print setting, as OrcaSlicer is thought to write it.
COMPARED_SETTINGS: dict[str, object] = {
    "printer_model": "Demo FDM",
    "nozzle_diameter": ["0.4"],
    "layer_height": "0.2",
    "initial_layer_print_height": "0.2",
    "wall_loops": "3",
    "top_shell_layers": "4",
    "bottom_shell_layers": "3",
    "sparse_infill_density": "15%",
    "sparse_infill_pattern": "grid",
    "enable_support": "1",
    "support_type": "normal(auto)",
    "support_threshold_angle": "30",
    "support_on_build_plate_only": "0",
    "brim_type": "outer_only",
    "brim_width": "5",
    "raft_layers": "0",
    "outer_wall_speed": ["60"],
    "inner_wall_speed": ["90"],
    "sparse_infill_speed": ["100"],
    "internal_solid_infill_speed": ["100"],
    "top_surface_speed": ["80"],
    "initial_layer_speed": ["30"],
    "initial_layer_infill_speed": ["50"],
    "travel_speed": ["200"],
    "line_width": "0.42",
    "outer_wall_line_width": "0.42",
    "inner_wall_line_width": "0.45",
    "sparse_infill_line_width": "0.45",
    "internal_solid_infill_line_width": "0.42",
    "top_surface_line_width": "0.42",
    "initial_layer_line_width": "0.5",
    "support_line_width": "0.42",
    "print_flow_ratio": "1",
    "ironing_type": "top",
    "ironing_flow": "10%",
    "ironing_spacing": "0.15",
    "ironing_speed": "30",
    "enable_prime_tower": "1",
    "prime_tower_width": "35",
    "prime_volume": "45",
    "print_sequence": "by layer",
    "filament_type": ["PETG", "PETG"],
    "filament_colour": ["#111111", "#EEEEEE"],
    "filament_flow_ratio": ["0.95", "0.95"],
    "filament_max_volumetric_speed": ["16", "16"],
}


@dataclass(frozen=True)
class ComparedPlate:
    """One plate with one object, of which everything that is compared can be changed."""

    settings: Mapping[str, object] = field(default_factory=lambda: COMPARED_SETTINGS)
    size: float = 10
    transforms: tuple[str, ...] = (IDENTITY,)
    paint: str = ""  # attributes of the first triangle
    object_settings: Mapping[str, str] = field(default_factory=dict)
    plate_settings: Mapping[str, str] = field(default_factory=dict)
    # Shapes that only change settings: their size and the settings inside them.
    modifiers: tuple[tuple[float, Mapping[str, str]], ...] = ()
    slots: tuple[int, ...] = (1, 2)
    saved_on: str | None = None
    extra: Mapping[str, str | bytes] = field(default_factory=dict)


def _metadata(values: Mapping[str, str]) -> str:
    return "".join(f'<metadata key="{key}" value="{value}"/>' for key, value in values.items())


def compared_plate(path: Path, plate: ComparedPlate = ComparedPlate()) -> Path:
    body = tetrahedron(plate.size).replace('v3="1"/>', f'v3="1" {plate.paint}/>', 1)
    resources = f'<object id="1">{body}</object>'
    components = '<component objectid="1"/>'
    parts = (
        f'<part id="1" subtype="normal_part">{_metadata({"extruder": str(plate.slots[0])})}</part>'
    )

    for slot in plate.slots[1:]:
        parts += (
            f'<part id="1{slot}" subtype="normal_part">{_metadata({"extruder": str(slot)})}</part>'
        )

    for number, (size, settings) in enumerate(plate.modifiers, start=50):
        resources += f'<object id="{number}">{tetrahedron(size)}</object>'
        components += f'<component objectid="{number}"/>'
        parts += f'<part id="{number}" subtype="modifier_part">{_metadata(settings)}</part>'

    resources += f'<object id="9"><components>{components}</components></object>'
    build = "".join(f'<item objectid="9" transform="{one}"/>' for one in plate.transforms)
    instances = "".join(
        f"<model_instance>{_metadata({'object_id': '9', 'instance_id': str(number)})}"
        "</model_instance>"
        for number in range(len(plate.transforms))
    )
    layout = (
        f'<config><object id="9">{_metadata({"name": "thing", **plate.object_settings})}{parts}'
        f"</object><plate>{_metadata({'plater_id': '1', **plate.plate_settings})}{instances}"
        "</plate></config>"
    )
    dates = {"ModificationDate": plate.saved_on} if plate.saved_on else {}
    members: dict[str, str | bytes] = {
        "_rels/.rels": relationships(),
        "3D/3dmodel.model": model_xml(resources, build, dates),
        "Metadata/model_settings.config": layout,
        "Metadata/project_settings.config": json.dumps(dict(plate.settings)),
    }

    return write_zip(path, members | dict(plate.extra))


def gcode_comments(
    grams: str = "11.55",
    time: str = "1h 5m 25s",
    *,
    commands: bool = False,
    thumbnail: bytes | None = None,
) -> str:
    """A file in the shape OrcaSlicer writes: header, thumbnail, then totals and settings."""
    lines = ["; HEADER_BLOCK_START", "; generated by OrcaSlicer 2.5.4 on 2026-01-01"]
    lines += [f"; total estimated time: {time}", "; HEADER_BLOCK_END", ""]

    if thumbnail:
        import base64

        encoded = base64.b64encode(thumbnail).decode()
        lines.append(f"; thumbnail begin 64x64 {len(encoded)}")
        lines += [f"; {encoded[i : i + 78]}" for i in range(0, len(encoded), 78)]
        lines.append("; thumbnail end")

    if commands:
        lines.append("G28 ; home")

    lines += [
        "; filament used [mm] = 3000.00, 0.00",
        f"; filament used [g] = {grams}, 0.00",
        f"; total filament used [g] = {grams}",
        f"; estimated printing time (normal mode) = {time}",
        "; filament_type = PETG;PLA",
        "; filament_colour = #111111;#EEEEEE",
        "; nozzle_diameter = 0.4",
        "; printer_model = Demo FDM",
    ]

    return "\n".join(lines) + "\n"


def slice_info(plates: Mapping[str, str]) -> str:
    """``plates`` maps a plate index to the inner XML of its entry."""
    entries = "".join(
        f'<plate><metadata key="index" value="{index}"/>{inner}</plate>'
        for index, inner in plates.items()
    )

    return (
        '<config><header><header_item key="X-BBL-Client-Type" value="slicer"/>'
        '<header_item key="OrcaSlicer-Version" value="2.5.4"/></header>'
        f"{entries}</config>"
    )


def estimate(grams: str, seconds: int, channels: Sequence[str] = (), names: str = "") -> str:
    inner = (
        f'<metadata key="prediction" value="{seconds}"/><metadata key="weight" value="{grams}"/>'
    )
    inner += "".join(
        f'<filament id="{number}" type="PETG" color="#111111" used_g="{used}" used_m="1.0"/>'
        for number, used in enumerate(channels, start=1)
    )

    return inner + "".join(
        f'<object identify_id="{n}" name="{name}" skipped="false"/>'
        for n, name in enumerate(names.split(), start=1)
    )


def sliced_export(path: Path, plate_ids: Sequence[str], exported: str) -> Path:
    """An export without meshes that lists every plate but holds the slice of only one."""
    plates = "".join(
        f'<plate><metadata key="plater_id" value="{plate_id}"/>'
        f'<metadata key="gcode_file" value="'
        f'{f"Metadata/plate_{plate_id}.gcode" if plate_id == exported else ""}"/></plate>'
        for plate_id in plate_ids
    )

    return write_zip(
        path,
        {
            "_rels/.rels": relationships(),
            "3D/3dmodel.model": model_xml(""),
            "Metadata/model_settings.config": f"<config>{plates}</config>",
            "Metadata/slice_info.config": slice_info(
                {exported: estimate("11.55", 3925, ["11.55"], "bracket bracket lid")}
            ),
            f"Metadata/plate_{exported}.gcode": gcode_comments(commands=True),
        },
    )


def picture(size: int = 64, image_format: str = "PNG") -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (size, size), (200, 40, 40)).save(buffer, image_format)

    return buffer.getvalue()


def huge_picture_header(width: int, height: int) -> bytes:
    """A PNG that only claims its size; nothing of that size exists in the file."""
    header = struct.pack(">II", width, height) + bytes([8, 2, 0, 0, 0])

    def chunk(kind: bytes, data: bytes) -> bytes:
        import zlib

        return (
            struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        )

    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", b"") + chunk(b"IEND", b"")


def binary_stl(path: Path, triangles: int = 4, header: bytes = b"") -> Path:
    corners = [(0, 0, 0), (10, 0, 0), (0, 10, 0), (0, 0, 10)]
    faces = [(0, 2, 1), (0, 1, 3), (0, 3, 2), (1, 2, 3)]
    body = b""

    for number in range(triangles):
        points = [value for corner in faces[number % 4] for value in corners[corner]]
        body += struct.pack("<12fH", 0, 0, 0, *points, 0)

    path.write_bytes(header.ljust(80, b" ") + struct.pack("<I", triangles) + body)

    return path


def ascii_stl(path: Path, corner: str = "0 0 0") -> Path:
    path.write_text(
        "solid sample\n facet normal 0 0 1\n  outer loop\n"
        f"   vertex {corner}\n   vertex 10 0 0\n   vertex 0 10 0\n"
        "  endloop\n endfacet\nendsolid sample\n"
    )

    return path


def with_duplicate_member(path: Path, first: str, second: str) -> Path:
    """zipfile warns about equal names, so the second is written under a same-length alias."""
    alias = "~" * len(second)
    write_zip(path, {first: "a", alias: "b"})
    path.write_bytes(path.read_bytes().replace(alias.encode(), second.encode()))

    return path


def with_encrypted_flag(path: Path) -> Path:
    """Sets the "encrypted" bit of every entry, which is all the reader looks at."""
    write_zip(path, {"3D/3dmodel.model": model_xml("")})
    data = bytearray(path.read_bytes())

    for signature, flag_offset in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
        position = data.find(signature)

        while position >= 0:
            data[position + flag_offset] |= 1
            position = data.find(signature, position + 4)

    path.write_bytes(bytes(data))

    return path

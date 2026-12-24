"""What makes two objects the same, what the preview keeps and what stays unknown."""

import json
import struct
from decimal import Decimal
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from filamentry.imports.parsing.document import parse_document
from filamentry.imports.parsing.preview import build_preview
from filamentry.imports.parsing.reader import read_file
from filamentry.imports.parsing.scene import Instance, build_mesh
from filamentry.imports.parsing.types import ParsedFile, ParseLimits
from tests import parsing_samples as samples

_ROUND_BOXES = [(15, 25, 37), (10, 10, 10), (20, 35, 5), (12.5, 40, 7.5), (100, 100, 20)]
_TURNED = "0 1 0 -1 0 0 0 0 1"
_MIRRORED = "-1 0 0 0 1 0 0 0 1"


def _parse(path: Path, limits: ParseLimits | None = None) -> ParsedFile:
    output = path.parent / f"{path.name}.derived"
    output.mkdir(exist_ok=True)

    return parse_document(path, path.name, output, limits or ParseLimits())


def _fingerprint(path: Path) -> str:
    geometry = _parse(path).geometry
    assert geometry is not None

    return geometry.fingerprint


@pytest.mark.parametrize("hole", [10.05, 10.1])
def test_a_small_change_of_fit_on_a_large_part_changes_the_fingerprint(
    hole: float, tmp_path: Path
) -> None:
    def plate(name: str, diameter: float) -> Path:
        resources = f'<object id="1">{samples.holed_plate(diameter)}</object>'

        return samples.placed_model(tmp_path / name, resources, [(1, samples.IDENTITY)])

    assert _fingerprint(plate("before.3mf", 10.0)) != _fingerprint(plate("after.3mf", hole))


@pytest.mark.parametrize("sides", _ROUND_BOXES)
def test_copies_placed_anywhere_are_one_object(
    sides: tuple[float, float, float], tmp_path: Path
) -> None:
    turns = ["1 0 0 0 1 0 0 0 1", _TURNED]
    items = [
        (1, f"{turns[n % 2]} {n * 41.317 + 0.0005} {n * 17.4} {n % 3 * 0.1}") for n in range(12)
    ]
    resources = f'<object id="1" name="box">{samples.box(*sides)}</object>'
    project = samples.placed_model(tmp_path / "copies.3mf", resources, items)
    single = samples.placed_model(tmp_path / "single.3mf", resources, [items[0]])

    parsed = _parse(project)

    assert [item.key for item in parsed.objects] == ["box"]
    assert parsed.geometry is not None
    assert parsed.geometry.fingerprint == _fingerprint(single)


def test_scaling_and_mirroring_on_the_plate_are_other_shapes(tmp_path: Path) -> None:
    resources = f'<object id="1">{samples.tetrahedron(10).replace('y="10"', 'y="20"')}</object>'
    placements = ["1 0 0 0 1 0 0 0 1", "2 0 0 0 2 0 0 0 2", _MIRRORED]

    fingerprints = [
        _fingerprint(
            samples.placed_model(tmp_path / f"{n}.3mf", resources, [(1, f"{linear} 0 0 0")])
        )
        for n, linear in enumerate(placements)
    ]

    assert len(set(fingerprints)) == 3


def test_a_component_turned_inside_its_assembly_changes_the_fingerprint(tmp_path: Path) -> None:
    def assembly(name: str, turn: str) -> Path:
        resources = (
            f'<object id="1">{samples.box(30, 4, 4)}</object>'
            f'<object id="2">{samples.box(2, 8, 2)}</object>'
            '<object id="3"><components><component objectid="1"/>'
            f'<component objectid="2" transform="{turn} 15 0 4"/></components></object>'
        )

        return samples.placed_model(tmp_path / name, resources, [(3, samples.IDENTITY)])

    straight = assembly("straight.3mf", "1 0 0 0 1 0 0 0 1")

    assert _fingerprint(straight) != _fingerprint(assembly("turned.3mf", _TURNED))


def _two_parts_with_equal_ids(path: Path, plates: bool) -> Path:
    items = "".join(
        f'<item objectid="1" p:path="/3D/Objects/{name}.model" transform="{samples.IDENTITY}"/>'
        for name in ("small", "large")
    )
    members = {
        "3D/3dmodel.model": samples.model_xml("", items),
        "3D/Objects/small.model": samples.model_xml(
            f'<object id="1" name="small">{samples.tetrahedron(5)}</object>'
        ),
        "3D/Objects/large.model": samples.model_xml(
            f'<object id="1" name="large">{samples.tetrahedron(20)}</object>'
        ),
    }

    if plates:
        reference = (
            '<plate><metadata key="plater_id" value="{}"/><model_instance>'
            '<metadata key="object_id" value="1"/><metadata key="instance_id" value="0"/>'
            "</model_instance></plate>"
        )
        members["Metadata/model_settings.config"] = (
            f"<config>{reference.format(1)}{reference.format(2)}</config>"
        )

    return samples.write_zip(path, members)


def test_equal_ids_in_two_parts_keep_their_own_names(tmp_path: Path) -> None:
    parsed = _parse(_two_parts_with_equal_ids(tmp_path / "parts.3mf", plates=False))

    assert [(item.name, item.size_x) for item in parsed.objects] == [
        ("small", Decimal(5)),
        ("large", Decimal(20)),
    ]
    assert parsed.geometry is not None
    assert parsed.geometry.component_names == ("small", "large")


def test_a_plate_naming_a_shared_id_is_left_unassigned(tmp_path: Path) -> None:
    parsed = _parse(_two_parts_with_equal_ids(tmp_path / "plates.3mf", plates=True))

    assert [plate.objects for plate in parsed.plates] == [(), ()]


def _glb(path: Path) -> dict[str, Any]:
    data = path.read_bytes()
    document: dict[str, Any] = json.loads(data[20 : 20 + struct.unpack_from("<I", data, 12)[0]])

    return document


def test_simplifying_the_preview_keeps_every_component(tmp_path: Path) -> None:
    side = 80
    points = [(x * 3, y * 3, 0) for x in range(side) for y in range(side)]
    faces = []

    for x in range(side - 1):
        for y in range(side - 1):
            corner = x * side + y
            faces.append((corner, corner + side, corner + 1))
            faces.append((corner + 1, corner + side, corner + side + 1))

    resources = (
        f'<object id="1" name="plate">{samples.mesh(points, faces)}</object>'
        f'<object id="2" name="pin">{samples.box(0.4, 0.4, 3)}</object>'
    )
    project = samples.placed_model(
        tmp_path / "pin.3mf", resources, [(1, samples.IDENTITY), (2, samples.IDENTITY)]
    )

    parsed = _parse(project, ParseLimits(max_preview_triangles=500))

    assert parsed.preview_simplified and parsed.preview_file and parsed.geometry
    document = _glb(tmp_path / "pin.3mf.derived" / parsed.preview_file)
    names = tuple(node["name"] for node in document["nodes"])
    assert names == parsed.geometry.component_names == ("plate", "pin")
    triangles = sum(a["count"] // 3 for a in document["accessors"] if a["type"] == "SCALAR")
    assert triangles <= 500


def test_a_component_that_clustering_collapses_becomes_its_box() -> None:
    # A thread thinner than any cell of its share: every triangle of it collapses.
    points = np.array([[n * 1e-4, 0.0, 0.0] for n in range(30)])
    points[1::3, 1] = 1e-4
    points[2::3, 2] = 1e-4
    mesh = build_mesh(points.reshape(-1), np.arange(30))
    instance = Instance(mesh, np.eye(4), 0, "speck")

    (node,), simplified = build_preview([instance], 1)

    assert simplified and node.name == "speck"
    assert len(node.triangles) == 12


@pytest.mark.parametrize("turn", ["1 0 0 0 1 0 0 0 1", _MIRRORED])
def test_preview_triangles_face_outwards_also_when_mirrored(turn: str, tmp_path: Path) -> None:
    resources = f'<object id="1">{samples.box(3, 4, 5)}</object>'
    project = samples.placed_model(tmp_path / "box.3mf", resources, [(1, f"{turn} 0 0 0")])
    original = _fingerprint(project)  # also writes the preview
    data = (tmp_path / "box.3mf.derived" / "preview.glb").read_bytes()
    document = _glb(tmp_path / "box.3mf.derived" / "preview.glb")
    start = 20 + struct.unpack_from("<I", data, 12)[0] + 8
    positions, indices = document["bufferViews"]
    vertices = np.frombuffer(
        data, "<f4", positions["byteLength"] // 4, start + positions["byteOffset"]
    ).reshape(-1, 3)
    triangles = np.frombuffer(
        data, "<u4", indices["byteLength"] // 4, start + indices["byteOffset"]
    ).reshape(-1, 3)
    a, b, c = (vertices[triangles[:, n]] for n in range(3))

    signed_volume = np.einsum("ij,ij->", a, np.cross(b, c)) / 6

    assert original
    # Positive: the sample box faces outwards, and a mirrored copy must still do so.
    assert signed_volume == pytest.approx(60)


def test_a_total_and_one_filament_that_disagree_inside_gcode_are_flagged(tmp_path: Path) -> None:
    source = tmp_path / "conflict.gcode"
    source.write_text("; filament used [g] = 15.00\n; total filament used [g] = 22.00\nG28\n")

    plate = _parse(source).plates[0]

    assert plate.total_grams == Decimal("22")
    [conflict] = plate.conflicts
    assert [value.amount for value in conflict.values] == [Decimal(22), Decimal(15)]


def test_the_total_of_a_gcode_with_several_filaments_is_read_past(tmp_path: Path) -> None:
    """D3, criterion 50: it is nowhere shown or stored."""
    source = tmp_path / "two-colours.gcode"
    source.write_text("; filament used [g] = 9.80, 2.60\n; total filament used [g] = 14.90\nG28\n")

    parsed = _parse(source)
    plate = parsed.plates[0]

    assert [channel.grams for channel in plate.channels] == [Decimal("9.8"), Decimal("2.6")]
    assert plate.total_grams is None
    assert not plate.conflicts
    assert plate.colour_change_waste == "probably_missing"
    assert "14.9" not in parsed.model_dump_json()


@pytest.mark.parametrize("unreadable", ["nan", "0.00"])
def test_a_filament_without_readable_grams_leaves_the_total_unknown(
    unreadable: str, tmp_path: Path
) -> None:
    source = tmp_path / "partly.gcode"
    source.write_text(
        f"; filament used [mm] = 5000, 1700\n; filament used [g] = 15.00, {unreadable}\nG28\n"
    )

    plate = _parse(source).plates[0]

    assert plate.total_grams is None
    assert [(c.channel, c.grams) for c in plate.channels] == [(1, Decimal("15")), (2, None)]


def _with_broken_member(path: Path, name: str) -> Path:
    data = bytearray(samples.one_object_project(path, {name: samples.picture()}).read_bytes())
    # The first bytes after the local header's name are the packed picture.
    position = data.find(name.encode()) + len(name)
    data[position : position + 8] = b"\xff" * 8
    path.write_bytes(bytes(data))

    return path


def test_a_damaged_embedded_picture_does_not_refuse_the_file(tmp_path: Path) -> None:
    parsed = _parse(_with_broken_member(tmp_path / "broken.3mf", "Metadata/plate_1.png"))

    assert parsed.geometry is not None and parsed.thumbnail_file
    assert [problem.code for problem in parsed.problems] == ["thumbnail_skipped"]


def test_a_thumbnail_reference_outside_the_file_is_skipped(tmp_path: Path) -> None:
    project = samples.one_object_project(
        tmp_path / "outside.3mf",
        {"_rels/.rels": samples.relationships(thumbnail="http://invalid.example/a.png")},
    )

    parsed = _parse(project)

    assert parsed.geometry is not None
    assert [problem.code for problem in parsed.problems] == ["thumbnail_skipped"]


def test_the_core_licence_name_is_read(tmp_path: Path) -> None:
    project = samples.write_zip(
        tmp_path / "licence.3mf",
        {
            "3D/3dmodel.model": samples.model_xml(
                f'<object id="1">{samples.tetrahedron(1)}</object>',
                metadata={"LicenseTerms": "CC0"},
            )
        },
    )

    assert _parse(project).metadata == {"licence": "CC0"}


def test_a_large_stl_fits_the_memory_limit(tmp_path: Path) -> None:
    # Two million triangles need far less than this when they are handled in blocks.
    source = tmp_path / "dense.stl"
    triangles = 2_000_000
    records = np.zeros(triangles, [("normal", "<f4", 3), ("corners", "<f4", (3, 3)), ("x", "<u2")])
    grid = np.random.default_rng(1).random((triangles, 3, 3), dtype=np.float32)
    records["corners"] = grid * 200
    source.write_bytes(bytes(80) + triangles.to_bytes(4, "little") + records.tobytes())

    parsed = read_file(
        source, source.name, tmp_path / "out", ParseLimits(memory_bytes=900 * 1024 * 1024)
    )

    assert parsed.geometry is not None and parsed.geometry.triangle_count == triangles
    assert parsed.preview_file and not parsed.problems


def test_running_out_of_memory_while_measuring_keeps_the_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*_: object) -> None:
        raise MemoryError

    monkeypatch.setattr("filamentry.imports.parsing.document.measure_groups", fail)

    parsed = _parse(samples.binary_stl(tmp_path / "part.stl"))

    assert parsed.geometry is None
    assert [problem.code for problem in parsed.problems] == ["too_complex_to_preview"]

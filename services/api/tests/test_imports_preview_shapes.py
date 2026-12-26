"""What the preview says about each shape, so that the viewer can tell which is which."""

import json
import struct
import zipfile
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from filamentry.imports.parsing import document, holes, preview
from filamentry.imports.parsing.document import parse_document
from filamentry.imports.parsing.types import ParsedFile, ParseLimits
from tests import parsing_samples as samples

_SETTINGS = "Metadata/model_settings.config"
_MOVED = "1 0 0 0 1 0 0 0 1 7 8 9"
# The corners and faces of a box, so that single faces can be left out.
_BOX_CORNERS = [(a, b, c) for a in (0, 10) for b in (0, 20) for c in (0, 30)]
_BOX_FACES = [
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


def _preview(path: Path) -> tuple[ParsedFile, dict[str, Any]]:
    output = path.parent / f"{path.name}.derived"
    output.mkdir(exist_ok=True)
    parsed = parse_document(path, path.name, output, ParseLimits())
    data = (output / "preview.glb").read_bytes()
    document = json.loads(data[20 : 20 + struct.unpack_from("<I", data, 12)[0]])

    return parsed, document


def _project(path: Path, copies: int = 2, assemble: str | None = None) -> Path:
    """Two plates: copies of a "clip" on the first, one "cap" on the second."""
    samples.split_project(
        path,
        [samples.SplitObject("clip", 10, copies=copies), samples.SplitObject("cap", 4)],
        [samples.Plate("1", [0]), samples.Plate("2", [1])],
    )

    if assemble is not None:
        with zipfile.ZipFile(path) as archive:
            members = {name: archive.read(name) for name in archive.namelist()}

        members[_SETTINGS] = members[_SETTINGS].replace(
            b"</config>", f"<assemble>{assemble}</assemble></config>".encode()
        )
        samples.write_zip(path, members)

    return path


def _assemble_item(object_id: int, instance: int, transform: str) -> str:
    return (
        f'<assemble_item object_id="{object_id}" instance_id="{instance}" '
        f'transform="{transform}" offset="0 0 0"/>'
    )


def _extras(document: dict[str, Any]) -> list[dict[str, Any]]:
    return [node["extras"] for node in document["nodes"]]


def test_every_node_says_which_object_plate_and_copy_it_is(tmp_path: Path) -> None:
    parsed, document = _preview(_project(tmp_path / "two.3mf"))

    found = [(e["object_key"], e["plate"], e["copy"]) for e in _extras(document)]
    assert found == [("clip", "1", 0), ("clip", "1", 1), ("cap", "2", 0)]
    assert {key for key, _, _ in found} == {one.key for one in parsed.objects}


def test_copies_share_one_mesh_and_differ_by_their_transform(tmp_path: Path) -> None:
    _, few = _preview(_project(tmp_path / "few.3mf", copies=2))
    _, many = _preview(_project(tmp_path / "many.3mf", copies=20))

    clips = [node for node in many["nodes"] if node["extras"]["object_key"] == "clip"]
    assert len({node["mesh"] for node in clips}) == 1
    assert len({tuple(node["matrix"]) for node in clips}) == 20
    # A plate full of copies doesn't grow the geometry.
    assert many["buffers"][0]["byteLength"] == few["buffers"][0]["byteLength"]

    # The mesh is in the object's own coordinates; the node moves it to where the file puts it:
    # the component offset (1, 2, 0) and 50 along x per build item.
    positions = many["accessors"][many["meshes"][clips[0]["mesh"]]["primitives"][0]["indices"] - 1]
    matrix = np.array(clips[1]["matrix"]).reshape(4, 4)
    moved_origin = np.array([*positions["min"], 1.0]) @ matrix
    assert list(moved_origin[:3]) == pytest.approx([101, 2, 0])


def test_a_normal_project_gives_no_assembled_position(tmp_path: Path) -> None:
    _, document = _preview(_project(tmp_path / "plain.3mf"))

    assert [e["assembled"] for e in _extras(document)] == [None, None, None]


def test_assemble_items_give_each_copy_its_assembled_matrix(tmp_path: Path) -> None:
    items = "".join(
        [
            _assemble_item(100, 0, _MOVED),
            _assemble_item(100, 1, "1 0 0 0 1 0 0 0 1 -5 0 0"),
            _assemble_item(101, 0, _MOVED),
        ]
    )

    _, document = _preview(_project(tmp_path / "fits.3mf", assemble=items))

    first, second, cap = (e["assembled"] for e in _extras(document))
    # Column by column, so the translation comes last. The copies share a mesh.
    assert first[12:15] == [7, 8, 9]
    assert second[12:15] == [-5, 0, 0]
    # The cap has its corners placed already (offset (1, 2, 0), third build item at x 150), so its
    # matrix first takes that placement away.
    assert cap[12:15] == pytest.approx([7 - 150, 8, 9])


@pytest.mark.parametrize(
    "items",
    [
        # Only repeats the place on the plate.
        _assemble_item(100, 0, "1 0 0 0 1 0 0 0 1 50 0 0"),
        _assemble_item(100, 0, "1 0 0 0 1 0 0 0 1 nan 0 0"),
        _assemble_item(100, 0, "0 0 0 0 0 0 0 0 0 1 1 1"),
        _assemble_item(100, 0, "1 2 3"),
        _assemble_item(100, 0, _MOVED) * 2,
        _assemble_item(100, 7, _MOVED),
        _assemble_item(999, 0, _MOVED),
    ],
)
def test_a_doubtful_assemble_item_gives_no_position(items: str, tmp_path: Path) -> None:
    _, document = _preview(_project(tmp_path / "doubt.3mf", assemble=items))

    assert [e["assembled"] for e in _extras(document)] == [None, None, None]


def test_an_stl_is_one_object_on_no_plate(tmp_path: Path) -> None:
    parsed, document = _preview(samples.binary_stl(tmp_path / "bracket.stl"))

    (node,) = document["nodes"]
    assert node["name"] == "bracket"
    assert node["extras"]["object_key"] == parsed.objects[0].key == "mesh"
    assert (node["extras"]["plate"], node["extras"]["copy"]) == (None, 0)


def test_each_shape_has_the_colour_of_its_filament_slot(tmp_path: Path) -> None:
    project = samples.split_project(
        tmp_path / "colours.3mf",
        [samples.SplitObject("clip", 10)],
        [samples.Plate("1", [0])],
        {"filament_type": ["PETG"], "filament_colour": ["#112233"]},
    )

    _, document = _preview(project)

    colours = _extras(document)[0]["colours"]
    assert colours == {"file_shape": ["#112233"], "file_plate": ["#112233"]}


def test_a_file_without_colours_names_none(tmp_path: Path) -> None:
    resources = f'<object id="1">{samples.box(3, 4, 5)}</object>'
    project = samples.placed_model(tmp_path / "grey.3mf", resources, [(1, samples.IDENTITY)])

    _, document = _preview(project)

    assert "colours" not in _extras(document)[0]


def _sliced_in_two_colours(path: Path, first_grams: str, second_grams: str) -> Path:
    channels = "".join(
        f'<filament id="{number}" type="PETG" color="{colour}" {grams}/>'
        for number, colour, grams in (
            (1, "#112233", first_grams),
            (2, "#445566", second_grams),
        )
    )
    settings = {"filament_type": ["PETG"] * 2, "filament_colour": ["#112233", "#445566"]}

    return samples.split_project(
        path,
        [samples.SplitObject("clip", 10)],
        [samples.Plate("1", [0])],
        settings,
        {
            "Metadata/slice_info.config": samples.slice_info(
                {"1": f'<metadata key="prediction" value="60"/>{channels}'}
            )
        },
    )


@pytest.mark.parametrize(
    ("first_grams", "second_grams", "expected"),
    [
        ('used_g="2"', 'used_g="9"', ["#445566"]),
        # Nobody knows which of the two is most of the plate.
        ('used_g="2"', "", None),
        ("", "", None),
    ],
)
def test_the_main_colour_of_a_plate_is_never_guessed(
    first_grams: str, second_grams: str, expected: list[str] | None, tmp_path: Path
) -> None:
    project = _sliced_in_two_colours(tmp_path / "duo.3mf", first_grams, second_grams)

    _, document = _preview(project)

    assert _extras(document)[0]["colours"].get("file_plate") == expected


def _open_box(tmp_path: Path, missing: int, copies: int = 1) -> Path:
    """A box without its first ``missing`` sides; sides 1 and 2 are opposite each other."""
    mesh = samples.mesh(_BOX_CORNERS, _BOX_FACES[2 * missing :])
    items = [(1, f"1 0 0 0 1 0 0 0 1 {50 * n} 0 0") for n in range(copies)]

    return samples.placed_model(
        tmp_path / f"open-{missing}.3mf", f'<object id="1">{mesh}</object>', items
    )


def _lines(document: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        node
        for node in document["nodes"]
        if document["meshes"][node["mesh"]]["primitives"][0].get("mode") == 1
    ]


@pytest.mark.parametrize(("missing", "expected"), [(0, 0), (1, 1), (2, 2)])
def test_holes_are_counted_and_their_rims_drawn(
    missing: int, expected: int, tmp_path: Path
) -> None:
    _, document = _preview(_open_box(tmp_path, missing))

    assert document["nodes"][0]["extras"]["hole_count"] == expected
    outlines = _lines(document)
    assert len(outlines) == (1 if expected else 0)

    if outlines:
        primitive = document["meshes"][outlines[0]["mesh"]]["primitives"][0]
        # Four edges around each missing side.
        assert document["accessors"][primitive["indices"]]["count"] == 4 * expected * 2
        shape = document["nodes"][0]["extras"]
        assert outlines[0]["extras"]["object_key"] == shape["object_key"]
        assert outlines[0]["extras"]["shape"] == shape["shape"]


def test_the_rims_of_copies_move_with_their_copy(tmp_path: Path) -> None:
    _, document = _preview(_open_box(tmp_path, 1, copies=3))

    shapes = [node for node in document["nodes"] if node not in _lines(document)]
    outlines = _lines(document)
    assert len({node["mesh"] for node in outlines}) == 1
    assert [(n["extras"]["copy"], n["matrix"]) for n in outlines] == [
        (n["extras"]["copy"], n["matrix"]) for n in shapes
    ]


@pytest.mark.parametrize(
    ("missing", "copies", "expected"), [(0, 1, 0), (1, 1, 1), (2, 1, 2), (1, 3, 1)]
)
def test_the_holes_of_a_file_are_counted_once(
    missing: int, copies: int, expected: int, tmp_path: Path
) -> None:
    path = _open_box(tmp_path, missing, copies)

    _, document = _preview(path)

    assert preview.hole_count(tmp_path / f"{path.name}.derived" / "preview.glb") == expected
    assert all("hole_count" not in node["extras"] for node in _lines(document))


def test_only_the_open_shape_of_an_object_has_a_rim(tmp_path: Path) -> None:
    closed = samples.mesh(_BOX_CORNERS, _BOX_FACES)
    opened = samples.mesh(_BOX_CORNERS, _BOX_FACES[2:])
    components = '<component objectid="1"/><component objectid="2"/>'
    resources = (
        f'<object id="1">{closed}</object><object id="2">{opened}</object>'
        f'<object id="3"><components>{components}</components></object>'
    )
    moved = "1 0 0 0 1 0 0 0 1 50 0 0"
    path = samples.placed_model(
        tmp_path / "parts.3mf", resources, [(3, samples.IDENTITY), (3, moved)]
    )

    _, document = _preview(path)

    lines = _lines(document)
    shapes = [node["extras"] for node in document["nodes"] if node not in lines]
    found = [(e["copy"], e["shape"], e["hole_count"]) for e in shapes]
    assert found == [(0, 0, 0), (0, 1, 1), (1, 0, 0), (1, 1, 1)]
    rims = [(node["extras"]["copy"], node["extras"]["shape"]) for node in lines]
    assert rims == [(0, 1), (1, 1)]


def test_a_long_rim_in_any_order_is_counted_quickly(monkeypatch: pytest.MonkeyPatch) -> None:
    corners = 100_000
    order = np.random.default_rng(1).permutation(corners)
    two_rims = order.reshape(2, -1)
    edges = np.concatenate([np.stack([rim, np.roll(rim, 1)], axis=1) for rim in two_rims])
    rounds = 0
    real_unique = np.unique

    def counting_unique(*args: Any, **kwargs: Any) -> Any:
        nonlocal rounds
        rounds += 1

        return real_unique(*args, **kwargs)

    monkeypatch.setattr(np, "unique", counting_unique)

    assert holes._count_holes(edges) == 2
    # Each round halves what is left, where one step per corner would take thousands.
    assert rounds <= 20


def test_too_many_open_edges_are_counted_but_not_drawn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(holes, "MAX_DRAWN_EDGES", 3)

    _, document = _preview(_open_box(tmp_path, 1))

    assert document["nodes"][0]["extras"]["hole_count"] == 1
    assert _lines(document) == []


def test_a_mesh_too_large_to_check_has_an_unknown_number_of_holes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(holes, "MAX_TRIANGLES_FOR_HOLES", 5)

    _, document = _preview(_open_box(tmp_path, 1))

    assert "hole_count" not in document["nodes"][0]["extras"]
    assert _lines(document) == []


@pytest.mark.parametrize(("triangles", "simplified"), [(300_000, False), (300_012, True)])
def test_the_light_version_keeps_up_to_300_000_triangles(
    triangles: int, simplified: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The thumbnail of so many triangles takes long and isn't what is tested.
    monkeypatch.setattr(document, "render", lambda nodes, target: None)
    # Not ``samples.binary_stl``, which adds one triangle at a time and takes minutes here.
    four = samples.binary_stl(tmp_path / "four.stl", triangles=4).read_bytes()
    large = tmp_path / "large.stl"
    large.write_bytes(four[:80] + struct.pack("<I", triangles) + four[84:] * (triangles // 4))

    parsed, _ = _preview(large)

    assert parsed.preview_simplified is simplified

"""Orca-style projects, sliced exports and G-code (H20 to H24, F1 to F5, A37, A38)."""

from decimal import Decimal
from pathlib import Path

import pytest
from PIL import Image

from filamentry.imports.parsing.document import parse_document
from filamentry.imports.parsing.types import ImportKind, ParsedFile, ParseLimits
from tests import parsing_samples as samples


def _parse(path: Path, limits: ParseLimits | None = None) -> ParsedFile:
    output = path.parent / f"{path.name}.derived"
    output.mkdir(exist_ok=True)

    return parse_document(path, path.name, output, limits or ParseLimits())


def test_split_project_reads_meshes_from_their_parts_despite_equal_ids(tmp_path: Path) -> None:
    project = samples.split_project(
        tmp_path / "split.3mf",
        [samples.SplitObject("small", 5), samples.SplitObject("large", 20)],
        [samples.Plate("01", [0]), samples.Plate("02", [1])],
    )

    parsed = _parse(project)

    assert parsed.kind is ImportKind.PROJECT
    assert [item.size_x for item in parsed.objects] == [5, 20]
    assert parsed.objects[0].fingerprint != parsed.objects[1].fingerprint
    assert [plate.slicer_plate_id for plate in parsed.plates] == ["01", "02"]
    assert [plate.object_names for plate in parsed.plates] == [("small",), ("large",)]
    assert parsed.authoring_tool == "OrcaSlicer-2.4.2"
    assert parsed.preview_file and parsed.thumbnail_file


def test_copies_are_counted_per_plate_under_one_object(tmp_path: Path) -> None:
    project = samples.split_project(
        tmp_path / "copies.3mf",
        [samples.SplitObject("rail", 5, copies=3), samples.SplitObject("lid", 8)],
        [samples.Plate("1", [0, 1])],
    )

    parsed = _parse(project)

    assert [item.key for item in parsed.objects] == ["rail", "lid"]
    assert [(o.key, o.copies) for o in parsed.plates[0].objects] == [("rail", 3), ("lid", 1)]


def test_same_name_with_different_shapes_gets_different_keys(tmp_path: Path) -> None:
    project = samples.split_project(
        tmp_path / "names.3mf",
        [samples.SplitObject("clip", 5), samples.SplitObject("clip", 9)],
    )

    keys = [item.key for item in _parse(project).objects]

    # The first keeps the plain name, so a later namesake does not rename an imported part.
    assert keys[0] == "clip"
    assert keys[1].startswith("clip#")


def test_fingerprint_ignores_position_names_and_settings(tmp_path: Path) -> None:
    first = samples.split_project(tmp_path / "a.3mf", [samples.SplitObject("one", 7)])
    second = samples.split_project(
        tmp_path / "b.3mf",
        [samples.SplitObject("renamed", 7, copies=2)],
        settings={"filament_type": ["ABS"], "layer_height": "0.1"},
    )

    geometries = [_parse(first).geometry, _parse(second).geometry]

    assert all(geometries)
    assert len({geometry.fingerprint for geometry in geometries if geometry}) == 1


def test_job_material_wins_over_the_printer_default(tmp_path: Path) -> None:
    project = samples.one_object_project(
        tmp_path / "material.3mf",
        {
            "Metadata/project_settings.config": (
                '{"filament_type": ["PETG"], "default_filament_profile": ["Demo PLA"]}'
            ),
            "Metadata/slice_info.config": samples.slice_info(
                {"1": '<filament id="1" used_g="3.0"/>'}
            ),
        },
    )

    assert _parse(project).plates[0].channels[0].material == "PETG"


def test_total_that_disagrees_with_its_filaments_is_flagged_not_added(tmp_path: Path) -> None:
    project = samples.one_object_project(
        tmp_path / "conflict.3mf",
        {
            "Metadata/slice_info.config": samples.slice_info(
                {"1": samples.estimate("22.00", 60, ["15.00", "5.00"])}
            )
        },
    )

    plate = _parse(project).plates[0]

    assert plate.total_grams == Decimal("22")
    assert sum(channel.grams or 0 for channel in plate.channels) == Decimal("20")
    assert len(plate.conflicts) == 1


def test_export_of_one_plate_leaves_the_others_not_in_this_file(tmp_path: Path) -> None:
    export = samples.sliced_export(tmp_path / "one.gcode.3mf", ["1", "2", "3"], "2")

    parsed = _parse(export)

    assert parsed.kind is ImportKind.SLICED_EXPORT
    assert parsed.geometry is None
    assert [plate.has_slice for plate in parsed.plates] == [False, True, False]
    assert not parsed.problems

    exported = parsed.plates[1]
    assert (exported.total_grams, exported.duration_s) == (Decimal("11.55"), 3925)
    assert exported.has_printable_payload and exported.payload_sha256
    assert [(o.key, o.copies) for o in exported.objects] == [("bracket", 2), ("lid", 1)]
    assert parsed.estimate_tool == "OrcaSlicer 2.5.4"
    assert parsed.plates[0].total_grams is None


def test_plain_gcode_and_gcode_3mf_give_the_same_figures(tmp_path: Path) -> None:
    plain = tmp_path / "part.gcode"
    plain.write_text(samples.gcode_comments(commands=True))
    export = samples.sliced_export(tmp_path / "part.gcode.3mf", ["1"], "1")

    from_gcode = _parse(plain)
    from_export = _parse(export)

    assert from_gcode.kind is ImportKind.GCODE

    for parsed in (from_gcode, from_export):
        plate = parsed.plates[0]
        assert (plate.total_grams, plate.duration_s) == (Decimal("11.55"), 3925)
        assert [(c.channel, c.grams) for c in plate.channels] == [(1, Decimal("11.55"))]
        assert parsed.estimate_tool == "OrcaSlicer 2.5.4"

    assert from_gcode.printer_model == "Demo FDM"
    assert from_gcode.nozzle_mm == Decimal("0.4")


def test_comment_only_gcode_is_not_printable(tmp_path: Path) -> None:
    source = tmp_path / "comments.gcode"
    source.write_text(samples.gcode_comments(thumbnail=samples.picture()))

    parsed = _parse(source)

    assert not parsed.plates[0].has_printable_payload
    assert parsed.plates[0].payload_sha256 is None
    assert parsed.thumbnail_file


def test_command_after_a_long_comment_header_is_noticed(tmp_path: Path) -> None:
    source = tmp_path / "late.gcode"
    source.write_text("; padding\n" * 200_000 + "G28\n")

    assert _parse(source).plates[0].has_printable_payload


def test_gcode_without_comments_keeps_everything_unknown(tmp_path: Path) -> None:
    source = tmp_path / "bare.gcode"
    source.write_text("G28\nG1 X1 Y1\n")

    plate = _parse(source).plates[0]

    assert (plate.total_grams, plate.duration_s, plate.channels) == (None, None, ())


def test_embedded_thumbnail_is_re_encoded(tmp_path: Path) -> None:
    project = samples.one_object_project(
        tmp_path / "picture.3mf", {"Metadata/plate_1.png": samples.picture()}
    )

    parsed = _parse(project)

    assert parsed.thumbnail_file == "thumbnail.webp" and not parsed.problems

    with Image.open(tmp_path / "picture.3mf.derived" / parsed.thumbnail_file) as thumbnail:
        # The embedded picture is a red square; a rendered view would be grey.
        colours = thumbnail.convert("RGB").resize((1, 1)).tobytes()
        assert colours[0] > 150 > colours[1]


def test_unusable_thumbnails_are_skipped_and_the_model_still_imports(tmp_path: Path) -> None:
    pictures = {
        "huge": samples.huge_picture_header(50_000, 50_000),
        "svg": b"<svg xmlns='http://www.w3.org/2000/svg'/>",
    }

    for name, data in pictures.items():
        project = samples.one_object_project(
            tmp_path / f"{name}.3mf", {"Metadata/plate_1.png": data}
        )

        parsed = _parse(project)

        assert parsed.geometry is not None
        assert [problem.code for problem in parsed.problems] == ["thumbnail_skipped"]
        assert parsed.thumbnail_file  # rendered from the mesh instead


def test_text_in_the_file_stays_plain_and_bounded(tmp_path: Path) -> None:
    name = "&lt;img onerror=x&gt; &quot;quoted&quot;&#10;" + "n" * 400
    project = samples.one_object_project(
        tmp_path / "names.3mf",
        {
            "Metadata/model_settings.config": (
                f'<config><object id="1"><metadata key="name" value="{name}"/></object></config>'
            )
        },
    )

    stored = _parse(project).objects[0].name

    assert stored is not None
    assert stored.startswith('<img onerror=x> "quoted" n')
    assert len(stored) == 255 and "\n" not in stored


def test_large_mesh_is_simplified_for_the_preview(tmp_path: Path) -> None:
    side = 60
    points = [(x, y, (x * y) % 3) for x in range(side) for y in range(side)]
    faces = []

    for x in range(side - 1):
        for y in range(side - 1):
            corner = x * side + y
            faces.append((corner, corner + side, corner + 1))
            faces.append((corner + 1, corner + side, corner + side + 1))

    project = samples.write_zip(
        tmp_path / "large.3mf",
        {
            "3D/3dmodel.model": samples.model_xml(
                f'<object id="1">{samples.mesh(points, faces)}</object>'
            )
        },
    )

    parsed = _parse(project, ParseLimits(max_preview_triangles=500))

    assert parsed.kind is ImportKind.PLAIN_MESH
    assert parsed.preview_simplified
    assert parsed.geometry is not None
    assert parsed.geometry.triangle_count == len(faces)  # measured on the original


def test_a_phone_shows_300_000_triangles_so_a_mesh_below_that_keeps_them_all(
    tmp_path: Path,
) -> None:
    parsed = _parse(samples.binary_stl(tmp_path / "fine.stl", triangles=250_000), ParseLimits())

    assert ParseLimits().max_preview_triangles == 300_000
    assert parsed.preview_file and not parsed.preview_simplified


def test_a_failing_preview_does_not_fail_the_import(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*_: object) -> None:
        raise RuntimeError("synthetic")

    monkeypatch.setattr("filamentry.imports.parsing.document.build_preview", fail)

    parsed = _parse(samples.binary_stl(tmp_path / "part.stl"))

    assert parsed.geometry is not None and parsed.preview_file is None
    assert [problem.code for problem in parsed.problems] == ["preview_failed"]

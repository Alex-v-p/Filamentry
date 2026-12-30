"""Handmade compatibility cases through the document reader."""

import hashlib
from base64 import b64encode
from decimal import Decimal
from pathlib import Path

import pytest

from filamentry.imports.parsing.document import parse_document
from filamentry.imports.parsing.types import FileContainer, ParsedFile, ParseLimits, ParseRefused
from tests import parsing_samples as samples
from tests.slicer_file_samples import NAME, VARIANTS, Variant, make_files


def _parse(path: Path, limits: ParseLimits | None = None) -> ParsedFile:
    output = path.with_suffix(path.suffix + ".derived")
    output.mkdir(exist_ok=True)
    return parse_document(path, path.name, output, limits or ParseLimits())


@pytest.mark.parametrize("variant", VARIANTS, ids=lambda variant: variant.name)
def test_plain_and_packaged_toolpaths_keep_the_same_facts(variant: Variant, tmp_path: Path) -> None:
    plain, sliced, _ = make_files(tmp_path, variant)
    digest = hashlib.sha256(plain.read_bytes()).hexdigest()
    many = variant.name == "bambu-header"

    for source in (plain, sliced):
        result = _parse(source)
        [plate] = result.plates
        assert plate.duration_s == 125
        assert result.estimate_tool == variant.generator
        assert result.printer_model == f"Démo {NAME}"
        assert result.nozzle_mm == Decimal("0.4")
        assert result.thumbnail_file
        assert plate.has_printable_payload and plate.payload_sha256 == digest
        assert plate.total_grams == (None if many else Decimal("3.25"))
        assert [c.grams for c in plate.channels] == (
            [Decimal("3.25"), Decimal("1.30")] if many else [Decimal("3.25")]
        )
        assert [c.material for c in plate.channels] == (["PETG", "PLA"] if many else ["PETG"])
        assert [c.metres for c in plate.channels] == (
            [Decimal(1), Decimal("0.4")] if many else [Decimal(1)]
        )
        assert not result.problems

        if source == sliced:
            assert result.container is FileContainer.SLICED_3MF
            assert (plate.slicer_plate_id, plate.name, plate.object_names) == ("2", NAME, (NAME,))


@pytest.mark.parametrize("variant", VARIANTS, ids=lambda variant: variant.name)
def test_saved_project_retains_names_units_and_settings(variant: Variant, tmp_path: Path) -> None:
    _, _, project = make_files(tmp_path, variant)

    result = _parse(project)

    assert result.container is FileContainer.PROJECT_3MF
    assert result.authoring_tool == variant.generator
    assert result.printer_model == f"Démo {NAME}"
    assert (result.nozzle_mm, result.layer_height_mm) == (Decimal("0.4"), Decimal("0.2"))
    assert result.geometry and result.geometry.unit == "mm"
    assert result.thumbnail_file
    assert result.estimate_tool is None and not result.problems
    assert [plate.slicer_plate_id for plate in result.plates] == ["1", "2"]
    assert result.plates[1].object_names == (NAME,)
    assert all(plate.duration_s is None and plate.total_grams is None for plate in result.plates)


def test_partial_figures_keep_their_slots_and_explain_unknown_values(tmp_path: Path) -> None:
    source = tmp_path / "partial.gcode"
    source.write_text(
        "; total estimated time: 1m garbage\n"
        "; filament used [g] = 3.25;bad;\n"
        "; filament used [cm³] = 2.4;0.96;0\n"
        "; filament used [mm] = 1000;bad;0\n"
        "; total filament used [g] = 8.00\n"
        "; filament_type = PETG;PLA;ABS\n"
        "G90",
        encoding="utf-8",
    )

    result = _parse(source)
    [plate] = result.plates

    assert plate.duration_s is None and plate.total_grams is None
    assert [(c.channel, c.grams, c.metres) for c in plate.channels] == [
        (1, Decimal("3.25"), Decimal(1)),
        (2, None, None),
    ]
    assert {problem.code for problem in result.problems} == {
        "slicer_time_unknown",
        "slicer_grams_unknown",
    }
    assert any("filament 2" in problem.message for problem in result.problems)


def test_volume_marks_used_slots_without_converting_to_grams(tmp_path: Path) -> None:
    source = tmp_path / "volume.gcode"
    source.write_text(
        "; filament used [cm3] = 0; 0.96\n; total estimated time: 2m 5s\nG90\n",
        encoding="utf-8",
    )

    result = _parse(source)
    [channel] = result.plates[0].channels
    assert (channel.channel, channel.grams, channel.metres) == (2, None, None)
    assert [problem.code for problem in result.problems] == ["slicer_grams_unknown"]


@pytest.mark.parametrize("name", ["model_settings.config", "slice_info.config"])
def test_malformed_optional_xml_keeps_the_shape_and_toolpath(name: str, tmp_path: Path) -> None:
    path = samples.one_object_project(
        tmp_path / "partial.gcode.3mf",
        {
            f"Metadata/{name}": "<config><plate>",
            "Metadata/plate_2.gcode": samples.gcode_comments(commands=True),
        },
    )

    result = _parse(path)

    assert result.geometry and result.plates[0].has_printable_payload
    assert result.plates[0].duration_s == 3925
    assert [problem.code for problem in result.problems] == ["slicer_metadata_skipped"]
    assert name in result.problems[0].message


def test_unreadable_layer_ranges_are_unknown_and_keep_the_model(tmp_path: Path) -> None:
    path = samples.one_object_project(
        tmp_path / "ranges.3mf",
        {
            "Metadata/project_settings.config": '{"sparse_infill_density": "20%"}',
            "Metadata/model_settings.config": (
                '<config><plate><metadata key="plater_id" value="1"/></plate></config>'
            ),
            "Metadata/layer_config_ranges.xml": "<objects><object>",
        },
    )

    result = _parse(path)

    assert result.geometry and result.plates[0].settings == {"infill": "20"}
    assert [problem.code for problem in result.problems] == ["slicer_metadata_skipped"]


def test_a_truncated_optional_json_keeps_the_shape_and_explains_the_warning(tmp_path: Path) -> None:
    path = samples.one_object_project(
        tmp_path / "project.3mf", {"Metadata/project_settings.config": '{"nozzle_diameter":'}
    )

    result = _parse(path)

    assert result.geometry and result.nozzle_mm is None
    assert [problem.code for problem in result.problems] == ["slicer_metadata_skipped"]


def test_safety_refusals_still_apply_to_optional_xml(tmp_path: Path) -> None:
    path = samples.one_object_project(
        tmp_path / "unsafe.3mf",
        {"Metadata/slice_info.config": '<!DOCTYPE m [<!ENTITY a "unsafe">]><config/>'},
    )

    with pytest.raises(ParseRefused) as refused:
        _parse(path)

    assert refused.value.code == "unsafe_xml"


def test_invalid_length_does_not_hide_a_reported_slot(tmp_path: Path) -> None:
    source = tmp_path / "partial.gcode"
    source.write_text(
        "; filament used [g] = 3.25\n; filament used [mm] = 1000, unreadable\n"
        "; total estimated time: 2m 5s\nG90\n",
        encoding="utf-8",
    )

    result = _parse(source)
    [plate] = result.plates

    assert plate.total_grams is None
    assert [(c.channel, c.grams, c.metres) for c in plate.channels] == [
        (1, Decimal("3.25"), Decimal(1)),
        (2, None, None),
    ]


def test_command_at_the_comment_cutoff_still_hashes_the_whole_payload(tmp_path: Path) -> None:
    payload = b";" + b" " * (256 * 1024 - 6) + b"\nG90 " + b" " * 1024 + b"\nG91\n"
    path = samples.write_zip(tmp_path / "cutoff.gcode.3mf", {"Metadata/plate_1.gcode": payload})

    result = _parse(path, ParseLimits(max_comment_bytes=1024))
    [plate] = result.plates

    assert plate.has_printable_payload
    assert plate.payload_sha256 == hashlib.sha256(payload).hexdigest()


def test_a_number_at_the_head_limit_is_never_read_partly(tmp_path: Path) -> None:
    first = b"; filament used [g] = 123456\n"
    prefix = b";" + b" " * (4 * 1024 * 1024 - len(first) + 2) + b"\n"
    payload = prefix + first + b";" + b" " * (1024 * 1024) + b"\nG90\n"
    source = tmp_path / "clipped.gcode"
    source.write_bytes(payload)

    result = _parse(source)

    assert result.plates[0].total_grams is None


def test_an_unusable_large_thumbnail_does_not_hide_a_smaller_picture(tmp_path: Path) -> None:
    source = tmp_path / "thumbnails.gcode"
    source.write_text(
        "; thumbnail begin 512x512 4\n; YmFk\n; thumbnail end\n"
        f"; thumbnail_PNG begin 64x64 100\n; {b64encode(samples.picture()).decode()}\n"
        "; thumbnail_PNG end\nG90\n",
        encoding="utf-8",
    )

    assert _parse(source).thumbnail_file


def test_packaged_channel_can_take_missing_fields_from_its_own_gcode_slot(tmp_path: Path) -> None:
    path = samples.write_zip(
        tmp_path / "partial.gcode.3mf",
        {
            "Metadata/slice_info.config": samples.slice_info(
                {"1": '<filament id="1" used_g="3.25" used_m="bad"/>'}
            ),
            "Metadata/plate_1.gcode": samples.gcode_comments(grams="3.25", commands=True),
        },
    )

    result = _parse(path)
    [channel] = result.plates[0].channels

    assert (channel.grams, channel.metres, channel.material, channel.colour_hex) == (
        Decimal("3.25"),
        Decimal(3),
        "PETG",
        "#111111",
    )


@pytest.mark.parametrize("with_valid_copy", [False, True])
def test_an_invalid_instance_number_does_not_assign_the_first_copy(
    tmp_path: Path, with_valid_copy: bool
) -> None:
    valid = (
        '<model_instance><metadata key="object_id" value="1"/>'
        '<metadata key="instance_id" value="0"/></model_instance>'
        if with_valid_copy
        else ""
    )
    path = samples.one_object_project(
        tmp_path / "project.3mf",
        {
            "Metadata/model_settings.config": (
                '<config><plate><metadata key="plater_id" value="1"/>'
                '<model_instance><metadata key="object_id" value="1"/>'
                '<metadata key="instance_id" value="bad"/></model_instance>'
                f"{valid}</plate></config>"
            )
        },
    )

    result = _parse(path)

    assert result.geometry and not result.plates[0].objects
    assert result.plates[0].contents_incomplete
    assert [problem.code for problem in result.problems] == ["slicer_metadata_skipped"]


@pytest.mark.parametrize("setting", ["1e999999999", "1e-999999"])
def test_an_out_of_range_setting_does_not_break_other_figures(setting: str, tmp_path: Path) -> None:
    source = tmp_path / "odd-setting.gcode"
    source.write_text(
        samples.gcode_comments(commands=True) + f"; sparse_infill_density = {setting}\n",
        encoding="utf-8",
    )

    result = _parse(source)
    [plate] = result.plates

    assert plate.total_grams == Decimal("11.55")
    assert "infill" not in plate.sliced_settings


def test_a_malformed_combined_print_time_is_not_read_as_a_valid_prefix(tmp_path: Path) -> None:
    source = tmp_path / "odd-time.gcode"
    source.write_text(
        "; model printing time: 12m; total estimated time: 13m unknown\n"
        "; total filament used [g] = 4\nG90\n",
        encoding="utf-8",
    )

    result = _parse(source)

    assert result.plates[0].duration_s is None
    assert [problem.code for problem in result.problems] == ["slicer_time_unknown"]


def test_padded_plate_ids_match_toolpaths_and_keep_the_layout_number(tmp_path: Path) -> None:
    path = samples.write_zip(
        tmp_path / "padded.gcode.3mf",
        {
            "Metadata/model_settings.config": (
                '<config><plate><metadata key="plater_id" value="002"/></plate></config>'
            ),
            "Metadata/slice_info.config": samples.slice_info(
                {"02": '<object name="Synthetic part" skipped="false"/>'}
            ),
            "Metadata/PLATE_2.GCODE": samples.gcode_comments(commands=True),
        },
    )

    result = _parse(path)
    [plate] = result.plates

    assert plate.slicer_plate_id == "002"
    assert plate.object_names == ("Synthetic part",)
    assert (plate.total_grams, plate.duration_s) == (Decimal("11.55"), 3925)
    assert plate.has_printable_payload


@pytest.mark.parametrize("header_label", ["filament used [g]", "total filament used [g]"])
def test_a_shorter_footer_keeps_every_header_slot(header_label: str, tmp_path: Path) -> None:
    path = tmp_path / "shorter-footer.gcode"
    path.write_text(
        f"; {header_label} = 3.25, 1.30, 2.10\nG90\n; filament used [g] = 3.25, 1.40\n",
        encoding="utf-8",
    )

    result = _parse(path)
    [plate] = result.plates

    assert [channel.grams for channel in plate.channels] == [Decimal("3.25"), None, Decimal("2.10")]
    assert plate.total_grams is None


def test_a_zero_volume_does_not_hide_unreadable_mass_and_length(tmp_path: Path) -> None:
    path = tmp_path / "zero-volume.gcode"
    path.write_text(
        "; filament used [g] = 3.25, bad\n; filament used [mm] = 1000, bad\n"
        "; filament used [cm3] = 2.4, 0\nG90\n",
        encoding="utf-8",
    )

    result = _parse(path)
    [plate] = result.plates

    assert [channel.grams for channel in plate.channels] == [Decimal("3.25"), None]
    assert plate.total_grams is None


def test_a_scalar_total_does_not_resolve_conflicting_slot_grams(tmp_path: Path) -> None:
    path = tmp_path / "conflicting-slot.gcode"
    path.write_text(
        "; total filament used [g] = 3.25\n; filament used [g] = 3.25\n"
        "G90\n; filament used [g] = 1.30\n",
        encoding="utf-8",
    )

    [plate] = _parse(path).plates
    [channel] = plate.channels

    assert channel.grams is None and plate.total_grams is None


def test_a_padded_setting_cannot_turn_twelve_grams_into_one(tmp_path: Path) -> None:
    path = tmp_path / "padded.gcode"
    key = "; filament used [g] = "
    path.write_text(f"{key}{' ' * (4095 - len(key))}12\nG90\n", encoding="utf-8")

    result = _parse(path)
    [plate] = result.plates

    assert plate.total_grams is None and not plate.channels
    assert any(problem.code == "slicer_grams_unknown" for problem in result.problems)


def test_invalid_plate_ids_are_not_repeated_in_warnings(tmp_path: Path) -> None:
    path = samples.write_zip(
        tmp_path / "unlabelled.gcode.3mf",
        {"Metadata/slice_info.config": samples.slice_info({"Synthetic/private/path": ""})},
    )

    result = _parse(path)

    assert {problem.code for problem in result.problems} == {
        "slicer_time_unknown",
        "slicer_grams_unknown",
    }
    assert all("Synthetic" not in problem.message for problem in result.problems)


def test_escaped_component_paths_are_relative_to_the_containing_part(tmp_path: Path) -> None:
    root = "3D/nested/root.model"
    components = (
        '<object id="1"><components>'
        '<component p:path="shapes/Part%20A.model" objectid="2"/></components></object>'
    )
    path = samples.write_zip(
        tmp_path / "escaped.3mf",
        {
            "_rels/.rels": samples.relationships("/" + root),
            root: samples.model_xml(components, '<item objectid="1"/>'),
            "3D/nested/shapes/Part A.model": samples.model_xml(
                f'<object id="2">{samples.tetrahedron(10)}</object>'
            ),
        },
    )

    result = _parse(path)

    assert result.geometry and result.geometry.triangle_count == 4


@pytest.mark.parametrize("profile", ["bad profile record", "object_id=1|0;bad"])
def test_unreadable_profile_is_unknown_and_reported(profile: str, tmp_path: Path) -> None:
    path = samples.one_object_project(
        tmp_path / "unreadable-profile.3mf",
        {
            "Metadata/model_settings.config": (
                '<config><plate><metadata key="plater_id" value="1"/>'
                '<model_instance><metadata key="object_id" value="1"/>'
                '<metadata key="instance_id" value="0"/></model_instance></plate></config>'
            ),
            "Metadata/layer_heights_profile.txt": profile,
        },
    )

    result = _parse(path)
    [object_on_plate] = result.plates[0].objects

    assert object_on_plate.height_profile is None
    assert [problem.code for problem in result.problems] == ["slicer_metadata_skipped"]

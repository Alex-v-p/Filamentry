"""What the reader finds for the comparison of plates (D3, "What is compared").

Everything here is synthetic. No real OrcaSlicer file was opened for it.
"""

from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from filamentry.imports import figure_facts
from filamentry.imports.figure_facts import PartLink
from filamentry.imports.figures.compare import Comparison, compare
from filamentry.imports.figures.rows import Row
from filamentry.imports.parsing import orca_names
from filamentry.imports.parsing.container import container_of_3mf
from filamentry.imports.parsing.document import parse_document
from filamentry.imports.parsing.moments import read_moment, slicing_date
from filamentry.imports.parsing.types import FileContainer, ParsedFile, ParseLimits
from tests import parsing_samples as samples
from tests.parsing_samples import COMPARED_SETTINGS, ComparedPlate, compared_plate

FIXTURES = Path(__file__).resolve().parents[3] / "docs" / "handover" / "fixtures" / "generated"
LARGER = "1.05 0 0 0 1.05 0 0 0 1.05 0 0 0"
TURNED = "0 1 0 -1 0 0 0 0 1 40 0 0"
ON_ITS_SIDE = "1 0 0 0 0 1 0 -1 0 0 0 0"
LINKS = {"thing": PartLink("part", "revision")}


def parse(path: Path, name: str | None = None, limits: ParseLimits | None = None) -> ParsedFile:
    output = path.parent / f"{path.name}.derived"
    output.mkdir(exist_ok=True)

    return parse_document(path, name or path.name, output, limits or ParseLimits())


def compared(tmp_path: Path, now: ComparedPlate, before: ComparedPlate) -> Comparison:
    facts = []

    for name, plate in (("now", now), ("before", before)):
        parsed = parse(compared_plate(tmp_path / f"{name}.3mf", plate))
        facts.append(figure_facts.plate_facts(parsed, parsed.plates[0], content=name, links=LINKS))

    return compare(*facts)


def with_setting(**changes: object) -> ComparedPlate:
    return ComparedPlate(settings={**COMPARED_SETTINGS, **changes})


PROFILE = {"Metadata/layer_heights_profile.txt": "object_id=1|0;0.2;5;0.1;10;0.2"}
RANGES = {
    "Metadata/layer_config_ranges.xml": (
        '<objects><object id="1"><range min_z="0" max_z="5">'
        '<option opt_key="layer_height">0.1</option></range></object></objects>'
    )
}


@pytest.mark.parametrize(
    ("row", "changed"),
    [
        (Row.SHAPE, ComparedPlate(size=11)),
        (Row.SCALE, ComparedPlate(transforms=(LARGER,))),
        (Row.DIRECTION, ComparedPlate(transforms=(ON_ITS_SIDE,))),
        (Row.COPIES, ComparedPlate(transforms=(samples.IDENTITY, TURNED))),
        (Row.PRINTER, with_setting(printer_model="Other FDM")),
        (Row.NOZZLE, with_setting(nozzle_diameter=["0.6"])),
        (Row.MATERIAL, with_setting(filament_type=["PETG", "PLA"])),
        (Row.COLOUR, with_setting(filament_colour=["#111111", "#C2362C"])),
        (Row.LAYER_HEIGHT, with_setting(initial_layer_print_height="0.3")),
        (Row.LAYER_HEIGHT, ComparedPlate(extra=RANGES)),
        (Row.WALLS, with_setting(wall_loops="4")),
        (Row.TOP_BOTTOM_LAYERS, with_setting(bottom_shell_layers="5")),
        (Row.INFILL, with_setting(sparse_infill_density="25%")),
        (Row.INFILL_PATTERN, with_setting(sparse_infill_pattern="gyroid")),
        (Row.SUPPORTS, with_setting(support_threshold_angle="45")),
        (Row.PAINTED_SUPPORTS, ComparedPlate(paint='paint_supports="4"')),
        (Row.BRIM_RAFT, with_setting(raft_layers="2")),
        (Row.PAINTED_COLOURS, ComparedPlate(paint='paint_color="8"')),
        (Row.SPEEDS, with_setting(travel_speed=["300"])),
        (Row.OBJECT_SETTINGS, ComparedPlate(object_settings={"wall_loops": "6"})),
        (Row.OBJECT_SETTINGS, ComparedPlate(modifiers=((3, {"wall_loops": "6"}),))),
        (Row.LINE_WIDTH, with_setting(top_surface_line_width="0.5")),
        (Row.FLOW, with_setting(filament_flow_ratio=["0.98", "0.95"])),
        (Row.HEIGHT_PROFILE, ComparedPlate(extra=PROFILE)),
        (Row.VOLUME_SPEED, with_setting(filament_max_volumetric_speed=["16", "12"])),
        (Row.IRONING, with_setting(ironing_spacing="0.2")),
        (Row.PRIME_TOWER, with_setting(prime_volume="60")),
        (Row.PRINT_ORDER, ComparedPlate(plate_settings={"print_sequence": "by object"})),
    ],
)
def test_a_project_saved_again_with_one_change(
    row: Row, changed: ComparedPlate, tmp_path: Path
) -> None:
    found = compared(tmp_path, changed, ComparedPlate())

    assert {one.row for one in found.differences} == {row}
    assert not found.missing_on_one_side


def test_all_26_rows_are_read(tmp_path: Path) -> None:
    found = compared(tmp_path, ComparedPlate(), ComparedPlate())

    assert found.is_same
    assert not found.missing_in_both


def test_numbers_are_compared_as_numbers_and_what_is_not_listed_is_ignored(tmp_path: Path) -> None:
    """Criterion 39: an unknown setting of a newer slicer changes nothing."""
    other = with_setting(
        layer_height="0.20",
        sparse_infill_density="15",
        outer_wall_speed=["60", "60.0"],
        new_one="7",
    )

    assert compared(tmp_path, other, ComparedPlate()).is_same


def test_turning_and_moving_on_the_plate_change_nothing(tmp_path: Path) -> None:
    assert compared(tmp_path, ComparedPlate(transforms=(TURNED,)), ComparedPlate()).is_same


def test_a_scaled_object_is_not_another_shape(tmp_path: Path) -> None:
    [difference] = compared(
        tmp_path, ComparedPlate(transforms=(LARGER,)), ComparedPlate()
    ).differences

    assert (difference.now, difference.made_for) == ("105", "100")

    # The same placed shape is the same, also when only one of the files scaled it.
    drawn_larger = ComparedPlate(size=10.5)
    assert compared(tmp_path, ComparedPlate(transforms=(LARGER,)), drawn_larger).is_same


def test_a_mirrored_object_is_another_shape(tmp_path: Path) -> None:
    mirrored = ComparedPlate(transforms=("-1 0 0 0 1 0 0 0 1 0 0 0",))
    found = compared(tmp_path, mirrored, ComparedPlate())

    assert [one.row for one in found.differences] == [Row.SHAPE]


def test_a_setting_that_the_file_does_not_name_is_missing(tmp_path: Path) -> None:
    silent = {name: value for name, value in COMPARED_SETTINGS.items() if name != "ironing_type"}

    found = compared(tmp_path, ComparedPlate(settings=silent), ComparedPlate())
    assert (found.missing_here, found.missing_there) == ((Row.IRONING,), ())

    found = compared(tmp_path, *[ComparedPlate(settings=silent)] * 2)
    assert found.missing_in_both == (Row.IRONING,)


def test_chain_72_a_renamed_setting_is_still_the_same(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    renamed = {
        **orca_names.SETTINGS,
        "walls": replace(orca_names.SETTINGS["walls"], names=("number_of_walls", "wall_loops")),
    }
    listed = orca_names.LISTED_NAMES | {"number_of_walls"}
    monkeypatch.setattr("filamentry.imports.parsing.plate_settings.SETTINGS", renamed)
    monkeypatch.setattr("filamentry.imports.parsing.plate_settings.LISTED_NAMES", listed)
    settings = {name: value for name, value in COMPARED_SETTINGS.items() if name != "wall_loops"}
    newer = ComparedPlate(settings={**settings, "number_of_walls": "3"})

    assert compared(tmp_path, newer, ComparedPlate()).is_same


# --- Which kind of file: chains 100 and 102 -------------------------------------------------------

COMMENTS = "; SIMULATION ONLY\n; estimated printing time (normal mode) = 30m 0s\n"


def container(
    tmp_path: Path, gcode: str | bytes, name: str = "a.3mf", member: str = "Metadata/plate_1.gcode"
) -> FileContainer | None:
    path = compared_plate(tmp_path / "file.3mf", ComparedPlate(extra={member: gcode}))

    return parse(path, name, ParseLimits(max_comment_bytes=1024)).container


@pytest.mark.parametrize(
    ("gcode", "expected"),
    [
        (COMMENTS, FileContainer.PROJECT_3MF),
        ("", FileContainer.PROJECT_3MF),
        ("\ufeff; a comment\n   ; and one after spaces\n\n", FileContainer.PROJECT_3MF),
        (f"{COMMENTS}G28 ; home\n", FileContainer.SLICED_3MF),
        (f"{COMMENTS}any other text\n", FileContainer.SLICED_3MF),
        # Comments up to the reading limit: nobody knows what comes after them.
        ("; a comment\n" * 200, FileContainer.SLICED_3MF),
    ],
)
def test_chain_102_a_command_in_a_plate_file_makes_a_sliced_file(
    gcode: str, expected: FileContainer, tmp_path: Path
) -> None:
    assert container(tmp_path, gcode) is expected
    assert container(tmp_path, gcode, member="metadata/PLATE_1.GCODE") is expected


def test_chain_102_without_a_sliced_plate_the_name_decides(tmp_path: Path) -> None:
    for name in ("x.gcode.3mf", "X.GCODE.3MF", "x.gcode (1).3mf", "x.gcode.3mf(1)"):
        assert container_of_3mf(name, has_sliced_plate=False) is FileContainer.SLICED_3MF

    assert container(tmp_path, COMMENTS, "estimated.gcode.3mf") is FileContainer.SLICED_3MF
    assert container_of_3mf("gcode.3mf", has_sliced_plate=False) is FileContainer.PROJECT_3MF


def test_chain_102_a_damaged_plate_file_counts_as_sliced(tmp_path: Path) -> None:
    text = "".join(f"; line {number} of a comment\n" for number in range(500))
    path = compared_plate(
        tmp_path / "damaged.3mf", ComparedPlate(extra={"Metadata/plate_1.gcode": text})
    )
    data = bytearray(path.read_bytes())
    start = data.find(b"Metadata/plate_1.gcode") + len("Metadata/plate_1.gcode") + 20
    data[start : start + 40] = b"\xff" * 40
    path.write_bytes(bytes(data))

    parsed = parse(path)

    assert parsed.container is FileContainer.SLICED_3MF
    assert parsed.geometry is not None


def test_chain_102_the_demo_file_is_a_project_with_its_own_figures(tmp_path: Path) -> None:
    parsed = parse_document(FIXTURES / "estimated.3mf", "estimated.3mf", tmp_path, ParseLimits())

    assert parsed.container is FileContainer.PROJECT_3MF
    assert figure_facts.can_be_project(parsed)
    grams = [[str(line.grams) for line in plate.channels] for plate in parsed.plates]
    assert grams == [["12.500"], ["15.000", "5.000"]]


def test_a_sliced_file_can_hold_the_shape_or_not(tmp_path: Path) -> None:
    with_shape = parse(
        compared_plate(tmp_path / "a.3mf", ComparedPlate(extra={"Metadata/plate_1.gcode": "G28"}))
    )
    without = parse(samples.sliced_export(tmp_path / "b.3mf", ["1"], "1"))

    assert (figure_facts.holds_shape(with_shape), figure_facts.holds_shape(without)) == (
        True,
        False,
    )
    assert not figure_facts.can_be_project(with_shape)
    assert not figure_facts.can_be_project(without)


# --- Settings of the slice ------------------------------------------------------------------------


def test_the_settings_used_for_slicing_count_for_the_figures(tmp_path: Path) -> None:
    gcode = f"{COMMENTS}; sparse_infill_density = 25%\n; total filament used [g] = 12.00\n"
    path = compared_plate(
        tmp_path / "a.3mf", ComparedPlate(extra={"Metadata/plate_1.gcode": gcode})
    )
    parsed = parse(path)
    project = figure_facts.plate_facts(parsed, parsed.plates[0], content="a", links=LINKS)
    sliced = figure_facts.sliced_facts(parsed, parsed.plates[0], content="a", links=LINKS)

    [difference] = compare(project, sliced).differences
    assert (difference.row, difference.now, difference.made_for) == (Row.INFILL, "15", "25")


def test_a_gcode_names_its_settings_in_its_notes(tmp_path: Path) -> None:
    path = tmp_path / "a.gcode"
    notes = {name: value for name, value in COMPARED_SETTINGS.items() if name != "ironing_type"}
    path.write_text(_as_notes(notes))
    parsed = parse(path)
    file = figure_facts.sliced_facts(parsed, parsed.plates[0], content="a", links={})
    project = parse(compared_plate(tmp_path / "p.3mf"))
    plate = figure_facts.plate_facts(project, project.plates[0], content="p", links=LINKS)

    found = compare(plate, file, holds_shape=False)

    assert not found.differences
    assert found.missing_there == (Row.IRONING,)
    assert parsed.container is FileContainer.GCODE


def _as_notes(settings: Mapping[str, object]) -> str:
    lines = ["; generated by OrcaSlicer 2.5.4 on 2026-01-09 at 10:30:00"]
    lines += ["; filament used [g] = 9.80, 2.60"]

    for name, value in settings.items():
        text = ";".join(value) if isinstance(value, list) else value
        lines.append(f"; {name} = {text}")

    return "\n".join(lines) + "\nG28\n"


# --- Dates ----------------------------------------------------------------------------------------


def test_dates_are_a_full_time_or_only_a_day(tmp_path: Path) -> None:
    only_day = read_moment("2026-01-15")
    assert only_day is not None and (only_day.day, only_day.at) == (date(2026, 1, 15), None)

    in_utc = read_moment("2026-01-15T10:00:00Z")
    assert in_utc is not None and in_utc.at == datetime(2026, 1, 15, 10, tzinfo=UTC)

    for nonsense in ("", "yesterday", "2026-13-40", "2026-01-15 27:00"):
        assert read_moment(nonsense) is None

    sliced = slicing_date("; generated by OrcaSlicer 2.5.4 on 2026-01-09 at 10:30:00\n")
    assert sliced is not None and sliced.at is not None and sliced.at.hour == 10

    path = compared_plate(tmp_path / "a.3mf", ComparedPlate(saved_on="2026-01-15"))
    assert parse(path).saved_at == only_day

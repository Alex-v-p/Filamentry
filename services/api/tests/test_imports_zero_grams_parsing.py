"""A written 0 is not a measurement: unknown filament use is never read as 0 g (I263, A37)."""

from decimal import Decimal
from pathlib import Path

import pytest

from filamentry.imports.parsing.document import parse_document
from filamentry.imports.parsing.types import ParsedPlate, ParseLimits
from tests import parsing_samples as samples


def _plate(path: Path) -> ParsedPlate:
    output = path.parent / f"{path.name}.derived"
    output.mkdir(exist_ok=True)

    return parse_document(path, path.name, output, ParseLimits()).plates[0]


def _sliced(
    tmp_path: Path, weight: str, *filaments: str, seconds: str = "1800", gcode: str | None = None
) -> ParsedPlate:
    """One sliced plate; each filament is the attributes after its id."""
    inner = (
        f'<metadata key="prediction" value="{seconds}"/><metadata key="weight" value="{weight}"/>'
    )
    inner += "".join(
        f'<filament id="{number}" {attributes}/>'
        for number, attributes in enumerate(filaments, start=1)
    )
    members = {"Metadata/slice_info.config": samples.slice_info({"1": inner})}

    if gcode is not None:
        members["Metadata/plate_1.gcode"] = gcode

    path = samples.one_object_project(tmp_path / "sliced.3mf", members)

    return _plate(path)


def _grams(plate: ParsedPlate) -> list[Decimal | None]:
    return [channel.grams for channel in plate.channels]


@pytest.mark.parametrize("weight", ["0.00", "12.00"])
@pytest.mark.parametrize(
    "zero",
    [
        'used_m="3.0" used_g="0.00"',  # filament was fed
        'used_g="0.00"',  # the file does not say
        'used_m="0.00" used_g="0.00" used_for_object="true"',  # the plate prints with it
    ],
)
def test_zero_grams_of_a_used_filament_leaves_it_and_the_total_unknown(
    weight: str, zero: str, tmp_path: Path
) -> None:
    plate = _sliced(tmp_path, weight, 'used_m="4.0" used_g="12.00"', zero)

    assert _grams(plate) == [Decimal(12), None]
    assert plate.total_grams is None
    assert [one.channel for one in plate.channels if one.grams is None] == [2]


def test_a_listed_but_unused_filament_is_a_real_zero(tmp_path: Path) -> None:
    plate = _sliced(tmp_path, "12.00", 'used_m="4.0" used_g="12.00"', 'used_m="0.00" used_g="0.00"')

    assert _grams(plate) == [Decimal(12), Decimal(0)]
    assert plate.total_grams == Decimal(12)
    assert not plate.conflicts


def test_a_sliced_plate_cannot_use_nothing(tmp_path: Path) -> None:
    plate = _sliced(tmp_path, "0.00", 'used_m="0.00" used_g="0.00"')

    assert _grams(plate) == [None]
    assert plate.total_grams is None


@pytest.mark.parametrize("seconds", ["0", "0.4"])
def test_a_print_time_of_zero_is_unknown(seconds: str, tmp_path: Path) -> None:
    plate = _sliced(tmp_path, "12.00", 'used_m="4.0" used_g="12.00"', seconds=seconds)

    assert plate.duration_s is None


@pytest.mark.parametrize(
    "comments",
    [
        "; filament used [mm] = 4000, 3000\n; filament used [g] = 12.00, 0.00\n",
        "; filament used [g] = 12.00, 0.00\n",  # no lengths: the file does not say
    ],
)
def test_gcode_zero_grams_overrules_a_stated_total(comments: str, tmp_path: Path) -> None:
    source = tmp_path / "zero.gcode"
    source.write_text(f"{comments}; total filament used [g] = 12.00\nG28\n")

    plate = _plate(source)

    assert _grams(plate) == [Decimal(12), None]
    assert plate.total_grams is None
    assert [one.channel for one in plate.channels if one.grams is None] == [2]


def test_a_fed_gcode_slot_without_grams_is_unknown(tmp_path: Path) -> None:
    source = tmp_path / "short.gcode"
    source.write_text(
        "; filament used [mm] = 4000, 3000\n; filament used [g] = 12\n"
        "; total filament used [g] = 12\nG28\n"
    )

    plate = _plate(source)

    assert _grams(plate) == [Decimal(12), None]
    assert plate.total_grams is None
    assert [one.channel for one in plate.channels if one.grams is None] == [2]


def test_a_slot_without_length_grams_or_use_mark_is_unused(tmp_path: Path) -> None:
    plate = _sliced(tmp_path, "12.00", 'used_m="4.0" used_g="12.00"', 'used_m="0"')

    assert _grams(plate) == [Decimal(12)]
    assert plate.total_grams == Decimal(12)


def test_a_sliced_plate_keeps_an_extra_gcode_filament_without_double_counting(
    tmp_path: Path,
) -> None:
    plate = _sliced(
        tmp_path,
        "17.00",
        'used_m="4.0" used_g="12.00"',
        gcode="; filament used [mm] = 4000, 1000\n; filament used [g] = 12.00, 5.00\nG28\n",
    )

    assert [channel.channel for channel in plate.channels] == [1, 2]
    assert _grams(plate) == [Decimal(12), Decimal(5)]
    assert plate.total_grams == Decimal(17)
    assert not plate.conflicts


def test_a_sliced_plate_does_not_keep_a_total_that_leaves_out_an_unknown_gcode_filament(
    tmp_path: Path,
) -> None:
    plate = _sliced(
        tmp_path,
        "12.00",
        'used_m="4.0" used_g="12.00"',
        gcode="; filament used [mm] = 4000, 1000\n; filament used [g] = 12.00\nG28\n",
    )

    assert _grams(plate) == [Decimal(12), None]
    assert plate.total_grams is None


def test_a_stated_total_is_the_grams_of_the_only_used_filament(tmp_path: Path) -> None:
    plate = _sliced(
        tmp_path,
        "12.25",
        'used_m="4.0" used_for_object="true"',
        'used_m="0.00" used_g="0.00"',
    )

    assert _grams(plate) == [Decimal("12.25"), Decimal(0)]
    assert plate.total_grams == Decimal("12.25")
    assert not plate.conflicts


def test_gcode_can_name_used_filament_by_length_and_give_only_total_grams(tmp_path: Path) -> None:
    source = tmp_path / "one-colour.gcode"
    source.write_text("; filament used [mm] = 0, 4000\n; total filament used [g] = 12.25\nG28\n")

    plate = _plate(source)

    assert [channel.channel for channel in plate.channels] == [2]
    assert _grams(plate) == [Decimal("12.25")]
    assert plate.total_grams == Decimal("12.25")

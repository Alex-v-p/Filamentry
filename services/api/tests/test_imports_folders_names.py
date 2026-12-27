"""Which files of a folder are one model by their names ("Grouping" in D3)."""

import pytest

from filamentry.imports.folders.names import stem_of, version_in, without_version


@pytest.mark.parametrize(
    ("path", "stem"),
    [
        ("grommet.stl", "grommet"),
        ("Grommet_6mm.stl", "grommet"),
        ("fan guard 92 mm.stl", "fan guard"),
        ("knob-v2.stl", "knob"),
        ("knob_r3.stl", "knob"),
        ("knob-2.stl", "knob"),
        ("knob (1).stl", "knob"),
        ("knob 2026-01-15.3mf", "knob"),
        ("hook-left.stl", "hook"),
        ("hook r.stl", "hook"),
        ("rail plate 3.gcode", "rail"),
        ("rail.gcode.3mf", "rail"),
        ("rail-final.stl", "rail"),
        ("ECC2_0.4_divider_PETG_0.2_2h5m.gcode", "divider"),
        ("deep/in/divider.3mf", "divider"),
        # Nothing is left, so the whole name counts.
        ("6mm.stl", "6mm"),
        ("v2.stl", "v2"),
        # Words that only hold such letters stay as they are.
        ("rover.stl", "rover"),
        ("lid.stl", "lid"),
    ],
)
def test_the_stem_leaves_out_sizes_versions_dates_and_sides(path: str, stem: str) -> None:
    assert stem_of(path) == stem


def test_the_name_of_the_filament_can_come_from_the_file() -> None:
    name = "ECC2_0.4_door_sign_PETG_CF_0.2_1h24m.gcode"

    assert stem_of(name, ["PETG_CF"]) == "door sign"


@pytest.mark.parametrize(
    ("path", "version"),
    [("knob.stl", None), ("knob-v2.stl", 2), ("knob_R10.stl", 10), ("knob-2.stl", None)],
)
def test_only_v_or_r_with_a_number_is_a_version(path: str, version: int | None) -> None:
    assert version_in(path) == version


def test_names_that_differ_in_the_version_alone_are_the_same() -> None:
    assert without_version("knob.stl") == without_version("knob-v2.stl")
    assert without_version("knob-left.stl") != without_version("knob-v2.stl")

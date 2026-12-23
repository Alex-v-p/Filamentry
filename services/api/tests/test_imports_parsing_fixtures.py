"""The handover fixtures, read through the real child process."""

import json
import struct
from decimal import Decimal
from pathlib import Path

import pytest
from PIL import Image

from filamentry.imports.parsing.reader import read_file
from filamentry.imports.parsing.types import ImportKind, ParsedFile

FIXTURES = next(
    parent / "docs/handover/fixtures"
    for parent in Path(__file__).resolve().parents
    if (parent / "docs/handover/fixtures").is_dir()
)


def _read(name: str, tmp_path: Path) -> ParsedFile:
    source = FIXTURES / name

    return read_file(source, source.name, tmp_path)


def _glb(path: Path) -> dict[str, object]:
    data = path.read_bytes()
    length = struct.unpack_from("<I", data, 12)[0]
    assert data[:4] == b"glTF"
    assert struct.unpack_from("<I", data, 8)[0] == len(data)

    document = json.loads(data[20 : 20 + length])
    assert isinstance(document, dict)

    return document


def test_unsliced_project_has_two_plates_without_any_estimate(tmp_path: Path) -> None:
    parsed = _read("generated/unsliced.3mf", tmp_path)

    assert parsed.kind is ImportKind.PROJECT
    assert [plate.slicer_plate_id for plate in parsed.plates] == ["1", "2"]
    assert parsed.estimate_tool is None

    for plate in parsed.plates:
        assert (plate.total_grams, plate.duration_s, plate.has_slice) == (None, None, False)
        assert plate.object_names


def test_partial_project_keeps_one_plate_unknown(tmp_path: Path) -> None:
    first, second = _read("generated/partial.3mf", tmp_path).plates

    assert (first.total_grams, first.duration_s) == (Decimal("12.50"), 1800)
    assert first.channels[0].colour_hex == "#111111"
    assert (second.total_grams, second.duration_s, second.has_slice) == (None, None, False)


def test_estimated_project_splits_material_and_never_adds_total_to_channels(
    tmp_path: Path,
) -> None:
    parsed = _read("generated/estimated.3mf", tmp_path)
    first, second = parsed.plates

    assert (first.total_grams, first.duration_s) == (Decimal("12.50"), 1800)
    assert (second.total_grams, second.duration_s) == (Decimal("20.00"), 3600)
    assert [channel.grams for channel in second.channels] == [Decimal("15"), Decimal("5")]
    assert {channel.material for channel in second.channels} == {"PETG"}
    assert not first.conflicts and not second.conflicts
    assert not any(plate.has_printable_payload or plate.payload_sha256 for plate in parsed.plates)


@pytest.mark.parametrize(("version", "height"), [("a", 18), ("b", 12)])
def test_sleeve_stl_size_and_derived_files(version: str, height: int, tmp_path: Path) -> None:
    parsed = _read(f"models/sleeve-{version}.stl", tmp_path)
    geometry = parsed.geometry

    assert geometry is not None
    assert (geometry.size_x, geometry.size_y, geometry.size_z) == (25, 27, height)
    assert (geometry.triangle_count, geometry.unit) == (776, None)
    assert parsed.preview_file and parsed.thumbnail_file and not parsed.problems

    assert _glb(tmp_path / parsed.preview_file)["asset"] == {
        "version": "2.0",
        "generator": "filamentry",
        "extras": {"unit": None, "up": "z", "simplified": False},
    }

    with Image.open(tmp_path / parsed.thumbnail_file) as thumbnail:
        assert (thumbnail.format, thumbnail.size, thumbnail.mode) == ("WEBP", (512, 512), "RGBA")


def test_the_two_sleeves_have_different_fingerprints(tmp_path: Path) -> None:
    a = _read("models/sleeve-a.stl", tmp_path / "a").geometry
    b = _read("models/sleeve-b.stl", tmp_path / "b").geometry

    assert a is not None and b is not None
    assert a.fingerprint != b.fingerprint

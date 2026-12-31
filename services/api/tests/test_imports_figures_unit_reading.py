"""The shape of an STL in another unit, by the limited reader process."""

from pathlib import Path

import pytest

from filamentry.imports.contracts_adding import ShapeMatch
from filamentry.imports.figure_unit_reading import KnownShape, read_in_unit
from filamentry.imports.parsing.types import ParseLimits, ParseRefused
from tests.test_imports_figures_unit_stored import LARGE_AGAIN, SMALL, a_block, read_block


def test_the_shape_in_inches_is_that_of_the_same_block_in_mm(tmp_path: Path) -> None:
    path = tmp_path / "small.stl"
    a_block(path, SMALL)
    small = read_block(tmp_path, "small-again", SMALL)
    large = read_block(tmp_path, "large", LARGE_AGAIN)
    others = [
        KnownShape(path=tmp_path / "large.stl", fingerprint=large.fingerprint),
        KnownShape(path=tmp_path / "small-again.stl", fingerprint=small.fingerprint),
    ]

    found = read_in_unit(path, "inch", others, ParseLimits())
    assert found.fingerprint not in (small.fingerprint, large.fingerprint)
    assert found.matches == (ShapeMatch.SAME, ShapeMatch.DIFFERENT)
    assert read_in_unit(path, "mm", [], ParseLimits()).fingerprint == small.fingerprint


def test_a_damaged_file_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "damaged.stl"
    path.write_bytes(b"solid nothing\nendsolid\n")

    with pytest.raises(ParseRefused):
        read_in_unit(path, "inch", [], ParseLimits())

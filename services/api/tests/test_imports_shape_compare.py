"""Same, mirrored, close or different shapes, read in the limited process (B98, B11, C48)."""

import struct
from pathlib import Path

import numpy as np
import pytest

from filamentry.imports.contracts_adding import ShapeMatch
from filamentry.imports.parsing import reader
from filamentry.imports.parsing.photos import save_small_copy
from filamentry.imports.parsing.types import ParseLimits
from tests.parsing_samples import huge_picture_header, picture

# A hook: an L of two boxes with a bump, so no turn and no mirror lays it on itself.
_BOXES = [((0, 0, 0), (30, 6, 5)), ((0, 6, 0), (6, 26, 5)), ((22, 6, 0), (27, 11, 8))]


def _box(low: tuple[float, ...], high: tuple[float, ...]) -> np.ndarray:
    corners = np.array(
        [[(high if bit & (1 << axis) else low)[axis] for axis in range(3)] for bit in range(8)],
        dtype=float,
    )
    faces = [
        (0, 2, 1), (1, 2, 3), (4, 5, 6), (5, 7, 6), (0, 1, 4), (1, 5, 4),
        (2, 6, 3), (3, 6, 7), (0, 4, 2), (2, 4, 6), (1, 3, 5), (3, 7, 5),
    ]  # fmt: skip

    triangles: np.ndarray = corners[np.array(faces)]

    return triangles


def _hook() -> np.ndarray:
    return np.concatenate([_box(low, high) for low, high in _BOXES])


def _turn(x: float, y: float, z: float) -> np.ndarray:
    turns = np.eye(3)

    for axis, angle in enumerate((x, y, z)):
        first, second = [other for other in range(3) if other != axis]
        one = np.eye(3)
        one[first, first] = one[second, second] = np.cos(angle)
        one[first, second], one[second, first] = -np.sin(angle), np.sin(angle)
        turns = turns @ one

    return turns


def _tube(sides: int) -> np.ndarray:
    """A round prism: many of its turns look alike."""
    angles = np.linspace(0, 2 * np.pi, sides, endpoint=False)
    ring = np.stack([10 * np.cos(angles), 10 * np.sin(angles), np.zeros(sides)], axis=1)
    top = ring + np.array([0, 0, 20])
    after = np.roll(np.arange(sides), -1)
    middle, high = np.zeros((sides, 3)), np.tile([0.0, 0, 20], (sides, 1))

    return np.concatenate(
        [
            np.stack([ring, ring[after], top], axis=1),
            np.stack([ring[after], top[after], top], axis=1),
            np.stack([middle, ring[after], ring], axis=1),
            np.stack([high, top, top[after]], axis=1),
        ]
    )


def _save(path: Path, triangles: np.ndarray) -> tuple[Path, str]:
    """The file, and the fingerprint that the reader gives its shape."""
    with path.open("wb") as target:
        target.write(b"\0" * 80 + struct.pack("<I", len(triangles)))

        for corners in triangles:
            target.write(struct.pack("<12fH", 0, 0, 0, *corners.reshape(-1), 0))

    parsed = reader.read_file(path, path.name, path.parent / f"{path.stem}-out")
    fingerprint = parsed.objects[0].fingerprint
    assert fingerprint is not None

    return path, fingerprint


def _compared(tmp_path: Path, first: np.ndarray, second: np.ndarray) -> ShapeMatch:
    shapes = [_save(tmp_path / f"{n}.stl", one) for n, one in enumerate((first, second))]

    return reader.compare_shapes(shapes[0], [shapes[1]])[0]


@pytest.mark.parametrize("angles", [(0, 0, 0.7), (np.pi / 2, 0, 0), (0.3, 1.1, -2.0)])
def test_a_shape_that_is_turned_and_moved_is_the_same(
    tmp_path: Path, angles: tuple[float, float, float]
) -> None:
    turned = _hook() @ _turn(*angles) + [120.0, -40.0, 7.5]

    assert _compared(tmp_path, _hook(), turned) is ShapeMatch.SAME


def test_a_mirrored_shape_is_never_the_same(tmp_path: Path) -> None:
    mirrored = (_hook() * [-1, 1, 1])[:, ::-1] @ _turn(0.4, 0.2, 0.9)

    assert _compared(tmp_path, _hook(), mirrored) is ShapeMatch.MIRRORED


def test_a_small_change_is_close_and_a_large_one_is_different(tmp_path: Path) -> None:
    hook = _hook()
    nudged = hook.copy()
    nudged[np.isclose(hook, 11).any(axis=2)] += [0, 0.05, 0]
    larger = hook * 1.05

    assert _compared(tmp_path, hook, nudged) is ShapeMatch.CLOSE
    assert _compared(tmp_path, hook, larger) is ShapeMatch.DIFFERENT


def test_a_point_that_moved_a_hundredth_is_not_the_same(tmp_path: Path) -> None:
    hook = _hook()
    moved = hook.copy()
    moved[(hook == hook[0, 0]).all(axis=2)] += 0.01

    assert _compared(tmp_path, hook, moved) is ShapeMatch.CLOSE


def test_a_round_shape_is_the_same_or_not_compared_but_never_different(tmp_path: Path) -> None:
    tube = _tube(64)

    assert _compared(tmp_path, tube, tube @ _turn(0.2, 0.5, 0.1)) is ShapeMatch.SAME


def test_too_slow_or_unreadable_counts_as_not_compared(tmp_path: Path) -> None:
    good = _save(tmp_path / "good.stl", _hook())
    broken = tmp_path / "broken.stl"
    broken.write_bytes(b"solid nothing")

    assert reader.compare_shapes(good, [good], timeout_s=0) == [ShapeMatch.NOT_COMPARED]
    assert reader.compare_shapes(good, [(broken, "x")]) == [ShapeMatch.NOT_COMPARED]
    assert reader.compare_shapes(good, [(good[0], "another")]) == [ShapeMatch.NOT_COMPARED]


@pytest.mark.parametrize("image_format", ["PNG", "JPEG", "WEBP"])
def test_a_photo_gets_a_small_copy(tmp_path: Path, image_format: str) -> None:
    photo = tmp_path / "photo"
    photo.write_bytes(picture(900, image_format))

    assert reader.draw_photo(photo, tmp_path / "out", ParseLimits())
    assert (tmp_path / "out" / reader.THUMBNAIL_NAME).read_bytes()[:4] == b"RIFF"


def test_a_photo_that_lies_about_itself_gets_none(tmp_path: Path) -> None:
    huge = tmp_path / "huge.png"
    huge.write_bytes(huge_picture_header(50_000, 50_000))
    fake = tmp_path / "fake.png"
    fake.write_bytes(b"<svg xmlns='http://www.w3.org/2000/svg'><script>1</script></svg>")

    assert not save_small_copy(huge, tmp_path / "small.webp")
    assert not reader.draw_photo(fake, tmp_path / "out", ParseLimits())

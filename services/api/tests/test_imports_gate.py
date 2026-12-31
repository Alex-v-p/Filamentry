"""What is turned down before anything is stored, and what is kept instead (B25, criterion 19)."""

import io
import struct

import pytest

from filamentry.imports import gate
from filamentry.imports.gate import RefusalCode, Refused
from filamentry.library.contracts import FileRole
from tests.parsing_samples import picture

LIMIT = 10_000


def binary_stl(promised: int, held: int, *, header: bytes = b"") -> bytes:
    return header.ljust(80, b"\0") + struct.pack("<I", promised) + b"\0" * (50 * held)


TEXT_STL = b"solid a\nfacet normal 0 0 1\nendfacet\nendsolid a\n"


@pytest.mark.parametrize(
    ("name", "content", "code"),
    [
        ("empty.stl", b"", RefusalCode.EMPTY),
        ("big.3mf", b"PK" + b"0" * LIMIT, RefusalCode.TOO_BIG),
        ("setup.exe", b"MZ\x90", RefusalCode.TYPE),
        ("photo.stl", picture(), RefusalCode.TYPE),
        ("photo.gcode", picture(), RefusalCode.TYPE),
        ("notes.3mf", b"plain text", RefusalCode.TYPE),
        ("zipped.stl", b"PK\x03\x04" + b"0" * 200, RefusalCode.TYPE),
        ("binary.gcode", b"G1\0\0", RefusalCode.TYPE),
        ("cut.stl", binary_stl(24, 18), RefusalCode.CUT_OFF),
        ("cut.stl", TEXT_STL.replace(b"endsolid a\n", b""), RefusalCode.CUT_OFF),
        ("cut.stl", TEXT_STL.replace(b"endsolid a\n", b"") + b"\n" * 5000, RefusalCode.CUT_OFF),
        ("tiny.stl", b"\1\2\3", RefusalCode.CUT_OFF),
    ],
)
def test_four_reasons_to_turn_a_file_down(name: str, content: bytes, code: RefusalCode) -> None:
    with pytest.raises(Refused) as refused:
        gate.role_of(io.BytesIO(content), name, LIMIT)

    assert refused.value.reason is code


@pytest.mark.parametrize(
    ("name", "content", "role"),
    [
        ("part.stl", binary_stl(4, 4), FileRole.MODEL),
        # The first letters say nothing when the size fits the header.
        ("part.stl", binary_stl(4, 4, header=b"solid part"), FileRole.MODEL),
        ("part.STL", TEXT_STL, FileRole.MODEL),
        # However much white space follows.
        ("part.stl", TEXT_STL + b" \n" * 2500, FileRole.MODEL),
        # Larger than its header says is damaged, not cut off: it is kept.
        ("damaged.stl", binary_stl(4, 90), FileRole.MODEL),
        # A real zip without a model in it is kept, and not read.
        ("no-model.3mf", b"PK\x03\x04", FileRole.MODEL),
        ("plate.gcode", b"; HEADER_BLOCK_START\n", FileRole.MODEL),
        ("photo.png", picture(), FileRole.IMAGE),
        ("page.png", b"<svg></svg>", FileRole.OTHER),
        ("logo.svg", b"<svg></svg>", FileRole.OTHER),
        ("photo.heic", b"....ftypheic", FileRole.OTHER),
        ("photo.heic", b"\x00\x00\x00\x14ftypheic\x00\x00\x00\x00mif1", FileRole.IMAGE),
        ("photo.jpg", b"\x00\x00\x00\x14ftypmif1\x00\x00\x00\x00heic", FileRole.IMAGE),
        ("manual.pdf", b"%PDF-1.7", FileRole.DOCUMENT),
        ("part.step", b"ISO-10303-21;", FileRole.CAD_SOURCE),
    ],
)
def test_everything_else_is_kept(name: str, content: bytes, role: FileRole) -> None:
    stream = io.BytesIO(content)

    assert gate.role_of(stream, name, LIMIT) is role
    # Whoever stores it reads it from the start.
    assert stream.tell() == 0


def test_a_refusal_gives_the_numbers() -> None:
    with pytest.raises(Refused) as cut_off:
        gate.role_of(io.BytesIO(binary_stl(2400, 1810)), "part.stl", 1_000_000)

    assert (cut_off.value.limit, cut_off.value.measured) == (2400, 1810)

    with pytest.raises(Refused) as too_big:
        gate.role_of(io.BytesIO(TEXT_STL), "part.stl", 10)

    assert (too_big.value.limit, too_big.value.measured) == (10, len(TEXT_STL))

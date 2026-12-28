"""What is turned down before anything is stored ("Behaviour: adding files" in D3).

Four reasons only: empty, too big, a type that isn't accepted, and a cut-off STL. The content
decides what a file is. Everything else that can't be read is kept, without being read.
"""

import os
from dataclasses import dataclass
from enum import StrEnum
from pathlib import PurePosixPath
from typing import BinaryIO

from filamentry.core.errors import DomainError
from filamentry.core.heic import is_heic
from filamentry.imports.parsing.stl import (
    HEADER_BYTES,
    binary_size,
    binary_triangle_count,
    looks_ascii,
)
from filamentry.library.contracts import FileRole

_HEAD_BYTES = 64 * 1024
_TAIL_BYTES = 4096

# Kept with a model and never read, by their ending.
KEPT_KINDS = {
    ".png": FileRole.IMAGE,
    ".jpg": FileRole.IMAGE,
    ".jpeg": FileRole.IMAGE,
    ".webp": FileRole.IMAGE,
    ".heic": FileRole.IMAGE,
    ".heif": FileRole.IMAGE,
    # It can hold active content: only ever a download.
    ".svg": FileRole.OTHER,
    ".pdf": FileRole.DOCUMENT,
    ".txt": FileRole.DOCUMENT,
    ".md": FileRole.DOCUMENT,
    ".step": FileRole.CAD_SOURCE,
    ".stp": FileRole.CAD_SOURCE,
    ".f3d": FileRole.CAD_SOURCE,
    ".fcstd": FileRole.CAD_SOURCE,
    ".scad": FileRole.CAD_SOURCE,
    ".dxf": FileRole.CAD_SOURCE,
    ".obj": FileRole.OTHER,
    ".zip": FileRole.OTHER,
}

# How files start that are never a model, whatever they are called.
_OTHER_CONTENT = (
    b"\x89PNG",
    b"\xff\xd8\xff",
    b"GIF8",
    b"RIFF",
    b"%PDF",
    b"MZ",
    b"\x7fELF",
    b"\x1f\x8b",
    b"7z\xbc\xaf",
    b"Rar!",
    b"<",
)
_ZIP = b"PK"


class RefusalCode(StrEnum):
    EMPTY = "empty_file"
    TOO_BIG = "file_too_large"
    TYPE = "type_not_accepted"
    CUT_OFF = "cut_off_stl"


class Refused(DomainError):
    """``limit`` and ``measured`` are bytes, or triangles for a cut-off STL."""

    status = 422
    title = "File turned down"

    def __init__(
        self, reason: RefusalCode, *, limit: int | None = None, measured: int | None = None
    ) -> None:
        super().__init__(
            _DETAILS[reason],
            code=reason.value,
            context={"limit": limit, "measured": measured},
        )
        self.reason = reason
        self.limit = limit
        self.measured = measured


_DETAILS = {
    RefusalCode.EMPTY: "This file is empty.",
    RefusalCode.TOO_BIG: "This file is over the size limit.",
    RefusalCode.TYPE: "This type of file isn't accepted.",
    RefusalCode.CUT_OFF: "This STL file is cut off. Export it again.",
}


@dataclass(frozen=True)
class _Content:
    head: bytes
    tail: bytes
    size: int


def role_of(stream: BinaryIO, name: str, max_bytes: int) -> FileRole:
    """What the file is, from its content. Raises ``Refused``. The stream ends at its start."""
    content = _look(stream)

    if content.size == 0:
        raise Refused(RefusalCode.EMPTY)

    if content.size > max_bytes:
        raise Refused(RefusalCode.TOO_BIG, limit=max_bytes, measured=content.size)

    suffix = PurePosixPath(name).suffix.lower()

    if suffix == ".3mf":
        # A zip without a model in it is kept, and says that it couldn't be read.
        if not content.head.startswith(_ZIP):
            raise Refused(RefusalCode.TYPE)

        return FileRole.MODEL

    if suffix == ".stl":
        _check_stl(content)

        return FileRole.MODEL

    if suffix == ".gcode":
        if b"\0" in content.head or _is_something_else(content.head):
            raise Refused(RefusalCode.TYPE)

        return FileRole.MODEL

    if suffix not in KEPT_KINDS:
        raise Refused(RefusalCode.TYPE)

    role = KEPT_KINDS[suffix]

    if role is FileRole.IMAGE and not _is_picture(content.head):
        return FileRole.OTHER

    return role


def _is_picture(head: bytes) -> bool:
    is_webp = head[:4] == b"RIFF" and head[8:12] == b"WEBP"

    return is_webp or head.startswith((b"\x89PNG", b"\xff\xd8\xff")) or is_heic(head)


def _look(stream: BinaryIO) -> _Content:
    size = stream.seek(0, os.SEEK_END)
    stream.seek(0)
    head = stream.read(_HEAD_BYTES)
    tail = _last_text(stream, size)
    stream.seek(0)

    return _Content(head, tail, size)


def _last_text(stream: BinaryIO, size: int) -> bytes:
    """The end of the file without the white space after it, however much of that there is."""
    end = size

    while end > 0:
        start = max(end - _TAIL_BYTES, 0)
        stream.seek(start)
        text = stream.read(end - start).rstrip()

        if text:
            end = start + len(text)
            break

        end = start

    start = max(end - _TAIL_BYTES, 0)
    stream.seek(start)

    return stream.read(end - start)


def _is_something_else(head: bytes) -> bool:
    return head.lstrip().startswith((*_OTHER_CONTENT, _ZIP)) or is_heic(head)


def _check_stl(content: _Content) -> None:
    """A binary STL that is larger than its header says is damaged, so it is kept."""
    if looks_ascii(content.head):
        lines = content.tail.splitlines()

        if not lines or not lines[-1].strip().lower().startswith(b"endsolid"):
            raise Refused(RefusalCode.CUT_OFF)

        return

    if len(content.head) >= HEADER_BYTES:
        promised = binary_triangle_count(content.head)

        # The size fits its header, so it is an STL whatever its first letters are.
        if content.size == binary_size(promised):
            return

    if _is_something_else(content.head):
        raise Refused(RefusalCode.TYPE)

    if len(content.head) < HEADER_BYTES:
        raise Refused(RefusalCode.CUT_OFF)

    if content.size < binary_size(promised):
        held = (content.size - HEADER_BYTES) // (binary_size(1) - HEADER_BYTES)

        raise Refused(RefusalCode.CUT_OFF, limit=promised, measured=held)

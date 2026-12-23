"""A ZIP archive that is only ever read in memory, with every unpacked byte counted."""

import zipfile
import zlib
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import IO

from filamentry.imports.parsing.types import ParseLimits, ParseRefused

# Below this size a high compression ratio is harmless and common in small repetitive parts.
_RATIO_FLOOR_BYTES = 16 * 1024 * 1024
_ALLOWED_COMPRESSION = (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)


def _damaged() -> ParseRefused:
    return ParseRefused("damaged_file", "The file is damaged: a part of it cannot be unpacked.")


class _CountingReader:
    def __init__(self, archive: Archive, stream: IO[bytes], packed_bytes: int) -> None:
        self._archive = archive
        self._stream = stream
        self._packed_bytes = max(packed_bytes, 1)
        self._unpacked_bytes = 0

    def read(self, size: int = 64 * 1024) -> bytes:
        try:
            data = self._stream.read(size)
        except zipfile.BadZipFile, zlib.error, EOFError:
            raise _damaged() from None

        self._unpacked_bytes += len(data)
        self._archive.count(len(data))

        limit = self._archive.limits.max_compression_ratio * self._packed_bytes

        if self._unpacked_bytes > max(limit, _RATIO_FLOOR_BYTES):
            raise ParseRefused(
                "suspicious_compression",
                "A part of this file expands far more than a model file does, so it was not read.",
            )

        return data


class Archive:
    def __init__(self, path: Path, limits: ParseLimits) -> None:
        self.limits = limits
        self._total_bytes = 0

        try:
            self._zip = zipfile.ZipFile(path)
        except zipfile.BadZipFile, NotImplementedError, UnicodeDecodeError, EOFError:
            raise ParseRefused(
                "incomplete_archive",
                "The file is cut off or damaged. Try exporting or copying it again.",
            ) from None

        self._members = self._checked_members()

    def _checked_members(self) -> dict[str, zipfile.ZipInfo]:
        entries = self._zip.infolist()

        if len(entries) > self.limits.max_entries:
            raise ParseRefused(
                "too_many_parts",
                f"The file has too many parts (the limit is {self.limits.max_entries}).",
            )

        members: dict[str, zipfile.ZipInfo] = {}
        seen: set[str] = set()

        for info in entries:
            _check_name(info.orig_filename)

            folded = info.filename.rstrip("/").casefold()

            if folded in seen:
                raise ParseRefused(
                    "conflicting_parts", "The file has conflicting parts with the same name."
                )

            seen.add(folded)

            if info.flag_bits & 0x1:
                raise ParseRefused(
                    "password_protected",
                    "The file is protected with a password. Save it without one.",
                )

            if info.compress_type not in _ALLOWED_COMPRESSION:
                raise ParseRefused(
                    "unsupported_compression",
                    "The file is packed in a way that model files do not use.",
                )

            if not info.is_dir():
                members[info.filename] = info

        if sum(info.file_size for info in members.values()) > self.limits.max_total_bytes:
            raise _too_large()

        return members

    def count(self, size: int) -> None:
        self._total_bytes += size

        if self._total_bytes > self.limits.max_total_bytes:
            raise _too_large()

    def names(self) -> tuple[str, ...]:
        return tuple(self._members)

    def __contains__(self, name: str) -> bool:
        return name in self._members

    @contextmanager
    def open(self, name: str) -> Iterator[_CountingReader]:
        info = self._members[name]

        try:
            stream = self._zip.open(info)
        except zipfile.BadZipFile, NotImplementedError, RuntimeError:
            raise _damaged() from None

        with stream:
            yield _CountingReader(self, stream, info.compress_size)

    def read(self, name: str, max_bytes: int) -> bytes | None:
        """The whole part, or None when it is larger than ``max_bytes``."""
        chunks: list[bytes] = []
        size = 0

        with self.open(name) as reader:
            while chunk := reader.read():
                size += len(chunk)

                if size > max_bytes:
                    return None

                chunks.append(chunk)

        return b"".join(chunks)

    def close(self) -> None:
        self._zip.close()


def _too_large() -> ParseRefused:
    return ParseRefused("too_large_unpacked", "The file is too large once unpacked.")


def _check_name(name: str) -> None:
    segments = name.removesuffix("/").split("/")
    unsafe = (
        "\\" in name
        or "\0" in name
        or name.startswith("/")
        or (len(name) > 1 and name[1] == ":")
        or any(segment in ("", ".", "..") for segment in segments)
    )

    if unsafe:
        raise ParseRefused(
            "unsafe_part_name", "The file has a part with an unsafe name, so it was not read."
        )

"""A zip file that is made piece by piece while it is sent."""

import io
import zipfile
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import override

_CHUNK_BYTES = 1024 * 1024


class _Outbox(io.RawIOBase):
    """What the zip writer wrote since the last look. It can't go back, like a connection."""

    def __init__(self) -> None:
        super().__init__()
        self._waiting = bytearray()

    @override
    def writable(self) -> bool:
        return True

    @override
    def write(self, data: object, /) -> int:
        written = bytes(memoryview(data))  # type: ignore[arg-type]
        self._waiting += written

        return len(written)

    def take(self) -> bytes:
        taken = bytes(self._waiting)
        self._waiting.clear()

        return taken


def zipped(files: Mapping[str, Path]) -> Iterator[bytes]:
    """The bytes of a zip with these files. Not compressed: 3MF files already are."""
    outbox = _Outbox()

    with zipfile.ZipFile(outbox, "w", zipfile.ZIP_STORED) as archive:
        for name, path in files.items():
            entry = zipfile.ZipInfo.from_file(path, name)

            with path.open("rb") as source, archive.open(entry, "w", force_zip64=True) as target:
                while chunk := source.read(_CHUNK_BYTES):
                    target.write(chunk)
                    yield outbox.take()

    yield outbox.take()

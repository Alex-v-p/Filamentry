"""Reading the watched root from disk: what is there, without following links out of it."""

import os
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

WATCHED_SUFFIXES = (".stl", ".3mf", ".gcode")


@dataclass(frozen=True)
class Listing:
    identity: str
    files: dict[str, tuple[int, int]]  # path -> size, modification time in ns
    skipped: list[str]
    unreadable_folders: list[str]


def read_root(root: Path) -> Listing | None:
    """Every candidate file under the root, or None when the root itself cannot be read."""
    try:
        status = root.stat()
        entries = list(os.scandir(root))
    except OSError:
        return None

    listing = Listing(f"{status.st_dev}:{status.st_ino}", {}, [], [])
    _walk(entries, "", listing)

    return listing


def _walk(entries: list[os.DirEntry[str]], prefix: str, listing: Listing) -> None:
    for entry in sorted(entries, key=lambda item: item.name):
        relative = f"{prefix}{entry.name}"

        if entry.name.startswith("."):
            continue

        try:
            if entry.is_symlink():
                listing.skipped.append(f"{relative} (a link, not followed)")
            elif entry.is_dir(follow_symlinks=False):
                _walk(list(os.scandir(entry.path)), f"{relative}/", listing)
            elif entry.is_file(follow_symlinks=False) and entry.name.lower().endswith(
                WATCHED_SUFFIXES
            ):
                status = entry.stat(follow_symlinks=False)
                listing.files[relative] = (status.st_size, status.st_mtime_ns)
        except OSError:
            listing.skipped.append(f"{relative} (cannot be read)")

            if entry.is_dir(follow_symlinks=False):
                listing.unreadable_folders.append(f"{relative}/")


@contextmanager
def open_inside(root: Path, relative: str) -> Iterator[BinaryIO]:
    """Opens a file for reading only when it really lies inside the root."""
    path = root / relative

    if not path.resolve().is_relative_to(root.resolve()):
        raise OSError("The path leads outside the watched folder.")

    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)

    with os.fdopen(descriptor, "rb") as stream:
        yield stream

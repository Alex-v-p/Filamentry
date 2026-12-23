"""Reading the watched root from disk: what is there, without following links out of it."""

import hashlib
import os
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

WATCHED_SUFFIXES = (".stl", ".3mf", ".gcode")
# On top of every ext4 disk, readable by root only and never holding files of the owner. Counting it
# as unreadable would make the list of such a disk incomplete for good.
REPAIR_FOLDER = "lost+found"
HASH_CHUNK_BYTES = 1024 * 1024


@dataclass(frozen=True)
class Listing:
    identity: str
    files: dict[str, tuple[int, int]]  # path -> size, modification time in ns
    skipped: list[str]
    # Files, and folders with a "/" at the end, that are there but could not be looked at.
    unreadable: list[str]

    @property
    def is_complete(self) -> bool:
        return not self.unreadable

    def may_hold(self, path: str) -> bool:
        """Whether the file can be there after all, in a part that could not be looked at."""
        return any(
            path.startswith(place) if place.endswith("/") else path == place
            for place in self.unreadable
        )


def identity_of(root: Path) -> str | None:
    """Which folder on which disk this is, or None when it can't be reached.

    Another identity doesn't prove another disk: Btrfs and network shares have no device number
    (``st_dev``) of their own and get one from the kernel at every mount. ``watched_disk.py``
    compares the files then.

    The same identity hardly proves the same disk either: a second disk in the same slot gets the
    same ``st_dev``, and the top folder of every ext4 or Btrfs disk has the same ``st_ino``. The id
    of the file system (``f_fsid``) tells those two apart. Known limit: XFS, FAT and exFAT derive
    that id from the device number and some network shares have none, so there a disk that is
    swapped for one with the same numbers is not noticed.
    """
    try:
        status = root.stat()
        file_system_id = os.statvfs(root).f_fsid
    except OSError:
        return None

    return f"{status.st_dev}:{status.st_ino}:{file_system_id}"


def read_root(root: Path) -> Listing | None:
    """Every candidate file under the root, or None when the root itself cannot be read.

    Also None when another disk took its place on the way: the list is then about neither of them.
    """
    identity = identity_of(root)

    if identity is None:
        return None

    try:
        entries = list(os.scandir(root))
    except OSError:
        return None

    listing = Listing(identity, {}, [], [])
    _walk(entries, "", listing)

    return listing if identity_of(root) == identity else None


def _walk(entries: list[os.DirEntry[str]], prefix: str, listing: Listing) -> None:
    for entry in sorted(entries, key=lambda item: item.name):
        relative = f"{prefix}{entry.name}"

        if entry.name.startswith(".") or relative == REPAIR_FOLDER:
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

            is_folder = entry.is_dir(follow_symlinks=False)
            listing.unreadable.append(f"{relative}/" if is_folder else relative)


@contextmanager
def open_inside(root: Path, relative: str) -> Iterator[BinaryIO]:
    """Opens a file for reading only when it really lies inside the root."""
    path = root / relative

    if not path.resolve().is_relative_to(root.resolve()):
        raise OSError("The path leads outside the watched folder.")

    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)

    with os.fdopen(descriptor, "rb") as stream:
        yield stream


def content_hash(root: Path, relative: str) -> str:
    """The fingerprint the library gives these bytes, without storing a copy."""
    digest = hashlib.sha256()

    with open_inside(root, relative) as stream:
        while chunk := stream.read(HASH_CHUNK_BYTES):
            digest.update(chunk)

    return digest.hexdigest()

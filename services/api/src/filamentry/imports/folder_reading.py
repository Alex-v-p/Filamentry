"""Reading the watched root from disk: what is there, without following links out of it."""

import hashlib
import os
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import BinaryIO

WATCHED_SUFFIXES = (".stl", ".3mf", ".gcode")
# On top of every ext4 disk, readable by root only and never holding files of the owner. Counting it
# as unreadable would make the list of such a disk incomplete for good.
REPAIR_FOLDER = "lost+found"
# What a NAS or an operating system leaves on a disk by itself. A share with nothing else is empty.
SYSTEM_ENTRIES = frozenset(
    {"@eaDir", "#recycle", "$RECYCLE.BIN", "System Volume Information", "Thumbs.db", "desktop.ini"}
)
HASH_CHUNK_BYTES = 1024 * 1024


@dataclass(frozen=True)
class Listing:
    identity: str
    files: dict[str, tuple[int, int]]  # path -> size, modification time in ns
    skipped: list[str]
    # Files, and folders with a "/" at the end, that are there but could not be looked at.
    unreadable: list[str]
    # Every folder below the root, and those that hold nothing of the owner: at most hidden and
    # system entries, and folders that are empty in the same way. All with a "/" at the end.
    folders: set[str] = field(default_factory=set)
    empty_folders: set[str] = field(default_factory=set)
    # The folders on another file system than the folder around them, such as a mounted share, with
    # the identity of that file system.
    mounts: dict[str, str] = field(default_factory=dict)
    # Subfolders that wait for their disk or for an answer; see ``watched_subfolders.py``.
    blocked: set[str] = field(default_factory=set)

    @property
    def is_complete(self) -> bool:
        return not self.unreadable

    def may_hold(self, path: str) -> bool:
        """Whether the file can be there after all, in a part that could not be looked at."""
        return self.is_blocked(path) or self.is_unreadable(path)

    def is_blocked(self, path: str) -> bool:
        return any(path.startswith(subfolder) for subfolder in self.blocked)

    def is_unreadable(self, path: str) -> bool:
        return any(
            path.startswith(place) if place.endswith("/") else path == place
            for place in self.unreadable
        )

    def block(self, subfolders: set[str]) -> None:
        """Takes their files off the list, so that nothing reads them."""
        self.blocked.update(subfolders)

        for path in [path for path in self.files if self.is_blocked(path)]:
            del self.files[path]

    def mounts_around(self, path: str) -> dict[str, str]:
        return {
            mount: identity for mount, identity in self.mounts.items() if path.startswith(mount)
        }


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


def device_of(path: Path | str) -> int:
    """The number of the file system that holds this folder."""
    return Path(path).stat().st_dev


def read_root(root: Path) -> Listing | None:
    """Every candidate file under the root, or None when the root itself cannot be read.

    Also None when another disk took its place on the way: the list is then about neither of them.
    """
    identity = identity_of(root)

    if identity is None:
        return None

    try:
        entries = list(os.scandir(root))
        root_device = device_of(root)
    except OSError:
        return None

    listing = Listing(identity, {}, [], [])
    _walk(entries, "", root_device, listing)

    return listing if identity_of(root) == identity else None


def _walk(entries: list[os.DirEntry[str]], prefix: str, device: int, listing: Listing) -> bool:
    """Adds what is there to the list. False when none of it is something of the owner."""
    is_top_of_disk = prefix == "" or prefix in listing.mounts
    holds_something = False

    for entry in sorted(entries, key=lambda item: item.name):
        relative = f"{prefix}{entry.name}"

        if entry.name.startswith(".") or (is_top_of_disk and entry.name == REPAIR_FOLDER):
            continue

        counts = entry.name not in SYSTEM_ENTRIES

        try:
            if not _is_text(entry.name):
                _skip_odd_name(entry, relative, listing)
            elif entry.is_symlink():
                listing.skipped.append(f"{relative} (a link, not followed)")
            elif entry.is_dir(follow_symlinks=False):
                counts = _walk_folder(entry, f"{relative}/", device, listing) and counts
            elif entry.is_file(follow_symlinks=False) and _is_watched(entry.name):
                status = entry.stat(follow_symlinks=False)
                listing.files[relative] = (status.st_size, status.st_mtime_ns)
        except OSError:
            safe_name = _safe_text(relative)
            listing.skipped.append(f"{safe_name} (cannot be read)")

            is_folder = entry.is_dir(follow_symlinks=False)
            listing.unreadable.append(f"{relative}/" if is_folder else relative)

        holds_something = holds_something or counts

    return holds_something


def _walk_folder(
    entry: os.DirEntry[str], relative: str, parent_device: int, listing: Listing
) -> bool:
    """False when the folder is empty, see ``Listing.empty_folders``."""
    device = device_of(entry.path)
    listing.folders.add(relative)

    if device != parent_device:
        identity = identity_of(Path(entry.path))

        if identity is None:
            raise OSError("The file system of this folder went away.")

        listing.mounts[relative] = identity

    holds_something = _walk(list(os.scandir(entry.path)), relative, device, listing)

    if not holds_something:
        listing.empty_folders.add(relative)

    return holds_something


def _is_watched(name: str) -> bool:
    return name.lower().endswith(WATCHED_SUFFIXES)


def _is_text(name: str) -> bool:
    """False for a name whose bytes aren't valid UTF-8. The database can't store such a name."""
    try:
        name.encode()
    except UnicodeEncodeError:
        return False

    return True


def _safe_text(name: str) -> str:
    """The name with a replacement sign for every byte that isn't text."""
    return os.fsencode(name).decode(errors="replace")


def _skip_odd_name(entry: os.DirEntry[str], relative: str, listing: Listing) -> None:
    """Lists what can't be taken in because of its name.

    It doesn't make the list incomplete: no file that is known can have such a path.
    """
    is_folder = entry.is_dir(follow_symlinks=False)

    if is_folder or entry.is_symlink() or _is_watched(entry.name):
        ending = "/" if is_folder else ""
        note = "(cannot be read: the name is not valid text)"
        listing.skipped.append(f"{_safe_text(relative)}{ending} {note}")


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

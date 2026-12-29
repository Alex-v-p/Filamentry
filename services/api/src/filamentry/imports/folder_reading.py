"""Reading a watched folder from disk: what is there, without following links out of it.

Every path is relative to the location that was set at installation, also for a folder inside it.
Nothing here can write: files and folders are only listed and opened for reading.
"""

import errno
import hashlib
import os
import stat
from collections.abc import Collection, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import BinaryIO
from uuid import UUID

from filamentry.core.errors import FilesUnreachableError
from filamentry.imports.gate import KEPT_KINDS

WATCHED_SUFFIXES = (".stl", ".3mf", ".gcode")
# What the upload form accepts too: photos, notes and CAD files go along with a model.
ACCEPTED_SUFFIXES = (*WATCHED_SUFFIXES, *KEPT_KINDS)
# On top of every ext4 disk, readable by root only and never holding files of the owner. Counting it
# as unreadable would make the list of such a disk incomplete for good.
REPAIR_FOLDER = "lost+found"
# What a NAS or an operating system leaves on a disk by itself. A share with nothing else is empty.
SYSTEM_ENTRIES = frozenset(
    {"@eaDir", "#recycle", "$RECYCLE.BIN", "System Volume Information", "Thumbs.db", "desktop.ini"}
)
HASH_CHUNK_BYTES = 1024 * 1024
_READ_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK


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
    # Which watched folder this is, and its path with a "/" at the end. None: the whole location.
    folder_id: UUID | None = None
    prefix: str = ""
    suffixes: tuple[str, ...] = WATCHED_SUFFIXES
    # Folders inside this one that are watched apart, each with a "/" at the end.
    apart: frozenset[str] = frozenset()
    links: list[str] = field(default_factory=list)
    other_files: list[str] = field(default_factory=list)  # of a kind that isn't accepted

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


def mount_around(location: Path, place: str, top: str) -> tuple[str, str] | None:
    """The nearest folder, from this place up to the one below ``top``, that is on another file
    system than the folder around it. With a "/" at the end, and the identity of that file system.

    An ``OSError`` when it can't be said now.
    """
    path = PurePosixPath(place)

    while str(path) != top:
        folder = location / path

        if device_of(folder) != device_of(folder.parent):
            identity = identity_of(folder)

            if identity is None:
                raise OSError("The file system of this folder went away.")

            return f"{path}/", identity

        path = path.parent

    return None


def is_unreadable(error: OSError) -> bool:
    """Whether the owner's file is there and can't be read. Not when it went away, and not when
    Filamentry has no place for its copy: that says nothing about the file."""
    says_nothing = (
        None,
        errno.ENOENT,
        errno.ENOTDIR,
        errno.ELOOP,
        errno.ENOSPC,
        errno.EDQUOT,
    )

    return not isinstance(error, FilesUnreachableError) and error.errno not in says_nothing


def folder_inside(location: Path, place: str) -> Path | None:
    """The folder at this place. None: it isn't there, or a link on the way leads elsewhere."""
    path = location
    names = PurePosixPath(place)

    if place == ".":
        try:
            return location if stat.S_ISDIR(location.lstat().st_mode) else None
        except OSError:
            return None

    if not names.parts or names.is_absolute() or ".." in names.parts:
        return None

    for name in names.parts:
        path = path / name

        try:
            is_folder = stat.S_ISDIR(path.lstat().st_mode)
        except OSError, ValueError:
            return None

        if not is_folder:
            return None

    return path


def read_folder(
    location: Path, place: str, *, folder_id: UUID | None = None, apart: Collection[str] = ()
) -> Listing | None:
    """Like ``read_root``, for one folder inside the location. ``apart``: folders to leave alone."""
    folder = folder_inside(location, place)
    identity = None if folder is None else identity_of(folder)

    if folder is None or identity is None:
        return None

    try:
        entries = list(os.scandir(folder))
        device = device_of(folder)
    except OSError:
        return None

    listing = Listing(
        identity,
        {},
        [],
        [],
        folder_id=folder_id,
        prefix="" if place == "." else f"{place}/",
        suffixes=ACCEPTED_SUFFIXES,
        apart=frozenset(f"{one}/" for one in apart),
    )
    _walk(entries, listing.prefix, device, listing)

    return listing if identity_of(folder) == identity else None


def _walk(entries: list[os.DirEntry[str]], prefix: str, device: int, listing: Listing) -> bool:
    """Adds what is there to the list. False when none of it is something of the owner."""
    is_top_of_disk = prefix == listing.prefix or prefix in listing.mounts
    holds_something = False

    for entry in sorted(entries, key=lambda item: item.name):
        relative = f"{prefix}{entry.name}"

        if entry.name.startswith(".") or (is_top_of_disk and entry.name == REPAIR_FOLDER):
            continue

        counts = entry.name not in SYSTEM_ENTRIES

        if f"{relative}/" in listing.apart:
            continue

        try:
            if not _is_text(entry.name):
                _skip_odd_name(entry, relative, listing)
            elif entry.is_symlink():
                listing.skipped.append(f"{relative} (a link, not followed)")
                listing.links.append(relative)
            elif entry.is_dir(follow_symlinks=False):
                counts = _walk_folder(entry, f"{relative}/", device, listing) and counts
            elif not entry.is_file(follow_symlinks=False):
                pass
            elif _is_watched(entry.name, listing.suffixes):
                status = entry.stat(follow_symlinks=False)
                listing.files[relative] = (status.st_size, status.st_mtime_ns)
            elif counts:
                listing.other_files.append(relative)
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


def _is_watched(name: str, suffixes: tuple[str, ...]) -> bool:
    return name.lower().endswith(suffixes)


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

    if is_folder or entry.is_symlink() or _is_watched(entry.name, listing.suffixes):
        ending = "/" if is_folder else ""
        note = "(cannot be read: the name is not valid text)"
        listing.skipped.append(f"{_safe_text(relative)}{ending} {note}")


@contextmanager
def open_inside(root: Path, relative: str) -> Iterator[BinaryIO]:
    """Opens a file for reading only when it really lies inside the root.

    Folder by folder from the opened root, and never through a link, so nothing that is swapped
    meanwhile can lead outside.
    """
    place = PurePosixPath(relative)

    if not place.parts or place.is_absolute() or ".." in place.parts:
        raise OSError("The path leads outside the watched folder.")

    folder = os.open(root, os.O_RDONLY | os.O_DIRECTORY)

    try:
        for name in place.parts[:-1]:
            inner = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=folder)
            os.close(folder)
            folder = inner

        # Not blocking: a pipe under this name would wait for a writer for ever.
        descriptor = os.open(place.name, _READ_FLAGS, dir_fd=folder)
    finally:
        os.close(folder)

    with os.fdopen(descriptor, "rb") as stream:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise OSError("This is no ordinary file.")

        yield stream


def content_hash(root: Path, relative: str) -> str:
    """The fingerprint the library gives these bytes, without storing a copy."""
    digest = hashlib.sha256()

    with open_inside(root, relative) as stream:
        while chunk := stream.read(HASH_CHUNK_BYTES):
            digest.update(chunk)

    return digest.hexdigest()

"""Walking and emptying the folders of Filamentry, without ever following a link out of them."""

import os
from collections.abc import Callable, Iterator
from pathlib import Path

from filamentry.core.errors import ConflictError
from filamentry.core.settings import get_settings

NOT_WRITABLE = "folder_not_writable"

# Half-written files, and the links that a running backup holds.
HIDDEN_PREFIX = "."
# Linux makes it at the top of a disk, closed to everybody. Never a folder of Filamentry.
FOLDER_OF_THE_DISK = "lost+found"


def files_below(
    root: Path, *, skip: Callable[[Path], bool] = lambda _: False, must_read_all: bool = False
) -> Iterator[Path]:
    """Every file and link below ``root``. A link is given as itself, never followed.

    ``skip`` leaves out a file, or a folder with everything in it. What disappears meanwhile is left
    out as well. So is a folder that can't be read, unless ``must_read_all``: then it's an
    ``OSError``.
    """
    try:
        entries = sorted(os.scandir(root), key=lambda entry: entry.name)
    except FileNotFoundError:
        return
    except OSError:
        if must_read_all:
            raise

        return

    for entry in entries:
        path = Path(entry.path)

        if entry.name == FOLDER_OF_THE_DISK or skip(path):
            continue

        if entry.is_dir(follow_symlinks=False):
            yield from files_below(path, skip=skip, must_read_all=must_read_all)
        else:
            yield path


def size_of(path: Path) -> int:
    """0 when it is gone meanwhile. For a link its own few bytes. ``OSError`` when it is unknown."""
    try:
        return path.lstat().st_size
    except FileNotFoundError:
        return 0


def total_size(root: Path, *, skip: Callable[[Path], bool] = lambda _: False) -> int:
    """``OSError`` when a part of it can't be read: the rest alone would pass for everything."""
    return sum(size_of(path) for path in files_below(root, skip=skip, must_read_all=True))


def empty_folder(root: Path, *, skip: Callable[[Path], bool] = lambda _: False) -> int:
    """Deletes the files below ``root`` and returns how many bytes that freed.

    The folders themselves stay, because something may be about to write in them.
    """
    _require_only_rebuildable(root)
    freed = 0
    refused = False

    for path in files_below(root, skip=skip):
        try:
            size = size_of(path)
            path.unlink()
        except FileNotFoundError:
            continue
        except OSError:
            refused = True
            continue

        freed += size

    if refused and freed == 0:
        raise ConflictError(
            "The server can't write to that folder. The setup guide explains the rights it needs.",
            code=NOT_WRITABLE,
        )

    return freed


def _require_only_rebuildable(root: Path) -> None:
    """Refuses a folder that is, holds or lies in one with something that can't be made again.

    The folders are installation settings, so two of them can be the same by mistake, or be a link.
    """
    settings = get_settings()
    irreplaceable = (
        settings.originals_dir,
        settings.pictures_dir,
        settings.backups_dir,
        settings.watched_dir,
    )
    cleared = root.resolve()

    for folder in irreplaceable:
        other = folder.resolve()

        if cleared.is_relative_to(other) or other.is_relative_to(cleared):
            raise ConflictError(
                "This folder also holds files that can't be made again, so it isn't cleared.",
                code="folder_shared",
            )

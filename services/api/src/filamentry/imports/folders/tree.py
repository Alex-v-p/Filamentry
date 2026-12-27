"""The folders that the owner can choose from: only names below the location."""

import os
from collections.abc import Collection, Iterator
from pathlib import Path

from filamentry.core.errors import NotFoundError
from filamentry.core.settings import get_settings
from filamentry.imports.folder_reading import (
    ACCEPTED_SUFFIXES,
    REPAIR_FOLDER,
    SYSTEM_ENTRIES,
    folder_inside,
)
from filamentry.imports.folders.schemas import FolderTreeOut, TreeEntryOut

# On a large share counting every file would keep the owner waiting for minutes.
_MAX_ENTRIES = 50_000
# So that one large folder doesn't take what the others need.
_MIN_ENTRIES_EACH = 5_000


def folder_tree(under: str | None, watched: Collection[str]) -> FolderTreeOut:
    location = get_settings().watched_dir

    if not location.is_dir():
        return FolderTreeOut(has_location=False, entries=[])

    place = under.strip("/") if under else None
    top = folder_inside(location, place) if place else location

    if top is None:
        raise NotFoundError("This folder isn't there any more.")

    prefix = f"{place}/" if place else ""
    subfolders = sorted(_subfolders(top), key=lambda entry: entry.name.casefold())
    limit_each = max(_MIN_ENTRIES_EACH, _MAX_ENTRIES // max(len(subfolders), 1))

    return FolderTreeOut(
        has_location=True,
        entries=[
            TreeEntryOut(
                path=f"{prefix}{entry.name}",
                name=entry.name,
                readable_files=_count_files(Path(entry.path), limit_each),
                has_subfolders=any(True for _ in _subfolders(Path(entry.path))),
                is_watched=f"{prefix}{entry.name}" in watched,
            )
            for entry in subfolders
        ],
    )


def _entries(folder: Path) -> Iterator[os.DirEntry[str]]:
    """Without hidden and system entries."""
    with os.scandir(folder) as entries:
        for entry in entries:
            is_own = entry.name not in SYSTEM_ENTRIES and entry.name != REPAIR_FOLDER

            if is_own and not entry.name.startswith(".") and entry.name.isprintable():
                yield entry


def _subfolders(folder: Path) -> Iterator[os.DirEntry[str]]:
    """None of a folder that can't be read."""
    try:
        for entry in _entries(folder):
            if entry.is_dir(follow_symlinks=False):
                yield entry
    except OSError:
        return


def _count_files(folder: Path, limit: int) -> int | None:
    """None: not known, because there is more than ``limit`` or a part can't be read."""
    count = 0
    looked_at = 0
    waiting = [folder]

    try:
        while waiting:
            for entry in _entries(waiting.pop()):
                looked_at += 1

                if looked_at > limit:
                    return None

                if entry.is_dir(follow_symlinks=False):
                    waiting.append(Path(entry.path))
                elif entry.is_file(follow_symlinks=False):
                    count += entry.name.lower().endswith(ACCEPTED_SUFFIXES)
    except OSError:
        return None

    return count

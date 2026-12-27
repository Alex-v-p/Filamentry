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


class _Budget:
    def __init__(self) -> None:
        self.left = _MAX_ENTRIES


def folder_tree(under: str | None, watched: Collection[str]) -> FolderTreeOut:
    location = get_settings().watched_dir

    if not location.is_dir():
        return FolderTreeOut(has_location=False, entries=[])

    place = under.strip("/") if under else None
    top = folder_inside(location, place) if place else location

    if top is None:
        raise NotFoundError("This folder isn't there any more.")

    prefix = f"{place}/" if place else ""
    budget = _Budget()

    return FolderTreeOut(
        has_location=True,
        entries=[
            TreeEntryOut(
                path=f"{prefix}{entry.name}",
                name=entry.name,
                readable_files=_count_files(Path(entry.path), budget),
                has_subfolders=any(True for _ in _subfolders(Path(entry.path))),
                is_watched=f"{prefix}{entry.name}" in watched,
            )
            for entry in sorted(_subfolders(top), key=lambda entry: entry.name.casefold())
        ],
    )


def _entries(folder: Path) -> Iterator[os.DirEntry[str]]:
    """Without hidden and system entries, and without what can't be read."""
    try:
        with os.scandir(folder) as entries:
            for entry in entries:
                is_own = entry.name not in SYSTEM_ENTRIES and entry.name != REPAIR_FOLDER

                if is_own and not entry.name.startswith(".") and entry.name.isprintable():
                    yield entry
    except OSError:
        return


def _subfolders(folder: Path) -> Iterator[os.DirEntry[str]]:
    for entry in _entries(folder):
        if entry.is_dir(follow_symlinks=False):
            yield entry


def _count_files(folder: Path, budget: _Budget) -> int:
    count = 0
    waiting = [folder]

    while waiting and budget.left > 0:
        for entry in _entries(waiting.pop()):
            budget.left -= 1

            if entry.is_dir(follow_symlinks=False):
                waiting.append(Path(entry.path))
            elif entry.is_file(follow_symlinks=False):
                count += entry.name.lower().endswith(ACCEPTED_SUFFIXES)

    return count

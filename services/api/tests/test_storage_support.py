"""Shared by the tests of the storage module. Holds no tests itself."""

import json
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.core import disk
from filamentry.core.ids import new_id
from filamentry.core.settings import get_settings
from filamentry.library import service as library
from filamentry.library.contracts import DerivativeKind, FileRole, NewModel, NewModelFile
from filamentry.storage.models import SINGLE_ROW, DataMark

Factory = sessionmaker[Session]
SetFree = Callable[[int], None]

MB = 1_000_000

# The marks of the data in the test database, and of that of another server.
OWN_MARK = str(uuid4())
OTHER_MARK = str(uuid4())


@pytest.fixture
def set_free(monkeypatch: pytest.MonkeyPatch) -> SetFree:
    """How many bytes every disk has free, without filling one."""

    def set_to(free: int) -> None:
        monkeypatch.setattr(disk, "free_in", lambda _: free)

    return set_to


@pytest.fixture
def backups_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "backups"
    folder.mkdir(exist_ok=True)
    monkeypatch.setenv("FILAMENTRY_BACKUPS_DIR", str(folder))
    get_settings.cache_clear()

    return folder


@pytest.fixture
def own_mark(session_factory: Factory) -> str:
    """The migration made one, but the tables are emptied for every test."""
    with session_factory() as session, session.begin():
        session.add(DataMark(id=SINGLE_ROW, mark=UUID(OWN_MARK)))

    return OWN_MARK


def write_backup(backups_dir: Path, name: str, **values: Any) -> None:
    folder = backups_dir / name
    folder.mkdir()
    (folder / "result.json").write_text(json.dumps({"format": 1, **values}))


def write_good_backup(
    backups_dir: Path,
    name: str,
    at: datetime,
    *,
    entries: int = 0,
    originals: int = 0,
    mark: str | None = OWN_MARK,
) -> None:
    """``mark`` None: as an earlier version of ``scripts/backup`` wrote it."""
    write_backup(
        backups_dir,
        name,
        state="good",
        at=at.isoformat(),
        finished_at=at.isoformat(),
        entries=entries,
        originals=originals,
        size_bytes=5 * MB,
        mark=mark,
    )


def add_model(factory: Factory, name: str = "Fan guard", *, content: bytes = b"solid") -> UUID:
    """A model with one stored file and its two drawings. Returns the ID of the stored file."""
    source = get_settings().derived_dir.parent / f"{new_id()}.stl"
    source.write_bytes(content)

    with factory() as session, session.begin():
        created = library.create_model(session, OWNER, NewModel(name=name))

        with source.open("rb") as stream:
            stored = library.store_file(session, stream)

        library.attach_file(
            session,
            OWNER,
            NewModelFile(
                model_id=created.model_id,
                revision_id=None,
                stored_file_id=stored.id,
                display_name=f"{name}.stl",
                role=FileRole.MODEL,
            ),
        )
        folder = f"imports/{stored.id}"

        for kind, file_name in (
            (DerivativeKind.THUMBNAIL, "thumbnail.webp"),
            (DerivativeKind.PREVIEW_MESH, "preview.glb"),
        ):
            path = get_settings().derived_dir / folder / file_name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"x" * 1000)
            library.record_derivative(session, stored.id, kind, f"{folder}/{file_name}", "image/x")

    return stored.id


def contents_of(root: Path) -> dict[str, bytes]:
    return {
        str(path.relative_to(root)): path.read_bytes() for path in root.rglob("*") if path.is_file()
    }


def sentences_of(factory: Factory, action: str) -> list[str]:
    """The entries with this action: the sentence and the line under it, oldest first."""
    with factory() as session:
        rows = session.execute(
            text("SELECT summary FROM activity_events WHERE action = :action ORDER BY recorded_at"),
            {"action": action},
        )

        return [summary for (summary,) in rows]


class DiskFull(Exception):
    """What psycopg raises when PostgreSQL has no room."""

    sqlstate = "53100"


def database_without_room(*_: object, **__: object) -> None:
    raise OperationalError("INSERT", {}, DiskFull("could not extend file"))

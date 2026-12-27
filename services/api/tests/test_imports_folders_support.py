"""Shared helpers for the tests about watched folders: a real tree, and the worker on a clock."""

from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, sessionmaker

from filamentry.core.clock import utc_now
from filamentry.core.jobs import Job, JobRegistry, JobStatus, Lane, run_next_job
from filamentry.core.settings import get_settings
from filamentry.imports import jobs
from filamentry.imports.folders import checking
from filamentry.imports.models import ImportRecord
from filamentry.imports.parsing.types import FileContainer, ParsedFile
from filamentry.library.models import Model, StoredFile
from tests.test_imports_drafts_support import Incoming, content_for, incoming
from tests.test_imports_support import fake_reader, plate, project

__all__ = ["fake_reader", "incoming", "watcher"]

FOLDERS = "/api/v1/imports/folders"
_LANES = (Lane.PARSING, Lane.DEFAULT)


def one_shape(shape: str, *, container: FileContainer = FileContainer.STL) -> ParsedFile:
    return project(shape=shape, container=container)


@dataclass
class Watcher:
    incoming: Incoming
    now: datetime = field(default_factory=utc_now)

    @property
    def factory(self) -> sessionmaker[Session]:
        return self.incoming.factory

    @property
    def location(self) -> Path:
        return get_settings().watched_dir

    # --- The owner's files ---

    def write(
        self, path: str, parsed: ParsedFile | Exception | None = None, unique: str | None = None
    ) -> Path:
        """An STL is one part with a shape of its own, unless ``parsed`` says otherwise."""
        content = content_for(path, unique or path)
        place = self.location / path
        place.parent.mkdir(parents=True, exist_ok=True)
        place.write_bytes(content)
        self.incoming.reader.results[content] = parsed or one_shape(unique or path)

        return place

    # --- The page ---

    def send(self, method: str, url: str, json: Any = None, status: int | None = None) -> Any:
        answer = self.incoming.client.request(
            method, f"{FOLDERS}{url}", json=json, headers=self.incoming.key()
        )

        if status is not None:
            assert answer.status_code == status, answer.text

        return answer

    def get(self, url: str = "") -> Any:
        return self.send("GET", url, status=200).json()

    def watch(self, path: str, **choices: Any) -> str:
        folder_id: str = self.send("POST", "", {"path": path, **choices}, 201).json()["id"]

        return folder_id

    def choose(self, folder_id: str, *groups: dict[str, Any], **more: Any) -> None:
        version = self.get(f"/{folder_id}/first-look")["version"]
        choices = {"version": version, "groups": groups, **more}
        self.send("PATCH", f"/{folder_id}/first-look", choices, 204)

    def groups(self, folder_id: str) -> dict[str, dict[str, Any]]:
        """By name."""
        found = self.get(f"/{folder_id}/first-look")["groups"]["items"]

        return {group["name"]: group for group in found}

    def add(self, folder_id: str, *names: str) -> None:
        """ "Add" for these groups, or all that are ticked. The worker does the rest."""
        look = self.get(f"/{folder_id}/first-look")
        keys = [
            group["key"]
            for group in look["groups"]["items"]
            if (group["name"] in names if names else group["is_ticked"])
        ]
        choice = {"version": look["version"], "groups": keys}
        self.send("POST", f"/{folder_id}/first-look/add", choice, 204)
        self.work()

    def not_now(self, folder_id: str) -> None:
        version = self.get(f"/{folder_id}/first-look")["version"]
        choice = {"version": version, "groups": []}
        self.send("POST", f"/{folder_id}/first-look/add", choice, 204)
        self.work()

    def added(self, path: str, **choices: Any) -> str:
        """Watched, with everything that is clear in the library."""
        folder_id = self.watch(path, **choices)
        self.work()
        self.add(folder_id)

        return folder_id

    def paths(self, folder_id: str, section: str) -> list[str]:
        return sorted(item["path"] for item in self.get(f"/{folder_id}/{section}")["items"])

    # --- The worker ---

    def work(self, rounds: int | None = None) -> None:
        """Every job that waits, also those for a moment later. ``rounds``: stop halfway, after this
        many jobs of the first look."""
        registry = JobRegistry()
        jobs.register(registry)

        for _ in range(rounds or 1000):
            with self.factory() as session, session.begin():
                session.execute(
                    update(Job)
                    .where(Job.status == JobStatus.QUEUED)
                    .values(run_after=utc_now() - timedelta(seconds=1))
                )

            did_work = [run_next_job(self.factory, registry, lane) for lane in _LANES]

            if not any(did_work):
                return

        if rounds is not None:
            return

        raise AssertionError("The worker never got to the end.")

    def check(self, folder_id: str, times: int = 1) -> None:
        """Whole checks, ten minutes apart. A new file is seen by one and read by the next."""
        for _ in range(times):
            self.now += timedelta(minutes=10)
            checking.check_folder(self.factory, UUID(folder_id), self.now)
            self.work()

    # --- What is stored ---

    def count(self, table: type) -> int:
        with self.factory() as session:
            return session.scalar(select(func.count()).select_from(table)) or 0

    def models(self) -> list[str]:
        with self.factory() as session:
            return sorted(session.scalars(select(Model.name)))

    def imports(self) -> int:
        return self.count(ImportRecord)

    def stored(self) -> int:
        return self.count(StoredFile)

    def snapshot(self) -> dict[str, tuple[int, int, int, int, bytes]]:
        """Everything about the owner's files that a program can change."""
        found = {}

        for path in sorted(self.location.rglob("*")):
            status = path.lstat()
            content = path.read_bytes() if path.is_file() else b""
            found[str(path)] = (
                status.st_ino,
                status.st_mode,
                status.st_mtime_ns,
                status.st_ctime_ns,
                content,
            )

        return found


@pytest.fixture
def watcher(incoming: Incoming) -> Iterator[Watcher]:
    yield Watcher(incoming)


def sliced(grams: str = "9.80") -> ParsedFile:
    return ParsedFile.model_validate(
        {
            "kind": "gcode",
            "container": FileContainer.GCODE,
            "plates": [plate("1", grams=grams, has_slice=True, printable=True)],
        }
    )

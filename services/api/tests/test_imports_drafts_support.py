"""Shared helpers for the tests about files that wait for the owner."""

import io
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.core.jobs import JobRegistry, Lane, run_next_job
from filamentry.imports import jobs
from filamentry.imports.models import (
    Estimate,
    ImportRecord,
    ModelDraft,
    Plate,
    ProjectObject,
    SlicerProject,
)
from filamentry.imports.parsing.types import ParsedFile
from filamentry.library.models import Model, ModelFile, Part, Revision, StoredFile, Tag
from tests.test_imports_support import FakeReader, fake_reader

__all__ = ["fake_reader"]

API = "/api/v1/imports"
OF_THE_LIBRARY = (
    Model,
    Part,
    Revision,
    ModelFile,
    Tag,
    SlicerProject,
    Plate,
    ProjectObject,
    Estimate,
)


def solid(name: str = "part") -> bytes:
    """A small text STL that the gate accepts. The name makes the bytes unique."""
    return f"solid {name}\nfacet normal 0 0 1\nendfacet\nendsolid {name}\n".encode()


def content_for(file_name: str, unique: str) -> bytes:
    suffix = file_name.rsplit(".", 1)[-1].lower()

    if suffix == "stl":
        return solid(unique)

    if suffix == "3mf":
        return b"PK\x03\x04" + unique.encode()

    if suffix == "gcode":
        return f"; synthetic {unique}\n".encode()

    return unique.encode()


@dataclass
class Incoming:
    """Drops files on the page and lets the worker read them, over HTTP."""

    client: TestClient
    factory: sessionmaker[Session]
    reader: FakeReader
    sent: int = 0
    contents: dict[str, bytes] = field(default_factory=dict)

    def key(self) -> dict[str, str]:
        return {"Idempotency-Key": str(uuid4())}

    def send(
        self,
        name: str,
        parsed: ParsedFile | Exception | None = None,
        *,
        url: str = f"{API}/uploads/files",
        content: bytes | None = None,
        drop: UUID | None = None,
        headers: dict[str, str] | None = None,
    ) -> Any:
        self.sent += 1
        data = content or content_for(name, f"{name}-{self.sent}")
        self.contents[name] = data

        if parsed is not None:
            self.reader.results[data] = parsed

        return self.client.post(
            url,
            files={"file": (name, io.BytesIO(data))},
            data={"drop_id": str(drop or uuid4())},
            headers=headers or self.key(),
        )

    def drop(self, files: dict[str, ParsedFile | Exception | None]) -> list[str]:
        """One drop, read. Returns the IDs of the imports."""
        drop_id = uuid4()
        ids = []

        for name, parsed in files.items():
            answer = self.send(name, parsed, drop=drop_id)
            assert answer.status_code == 201, answer.text
            ids.append(answer.json()["id"])

        self.read()

        return ids

    def one(self, name: str, parsed: ParsedFile | Exception | None = None) -> dict[str, Any]:
        return self.get(self.drop({name: parsed})[0])

    def read(self) -> None:
        registry = JobRegistry()
        jobs.register(registry)

        while run_next_job(self.factory, registry, Lane.PARSING):
            pass

    def get(self, import_id: str) -> dict[str, Any]:
        answer = self.client.get(f"{API}/files/{import_id}")
        assert answer.status_code == 200, answer.text
        found: dict[str, Any] = answer.json()

        return found

    def say(self, page: dict[str, Any], **changes: Any) -> dict[str, Any]:
        answer = self.client.patch(
            f"{API}/files/{page['id']}/draft",
            json={"version": page["version"], "changes": changes},
            headers=self.key(),
        )
        assert answer.status_code == 200, answer.text
        found: dict[str, Any] = answer.json()

        return found

    def add(self, page: dict[str, Any], *, headers: dict[str, str] | None = None) -> Any:
        return self.client.post(
            f"{API}/files/{page['id']}/add",
            json={"version": page["version"], "outcome_key": page["review"]["outcome_key"]},
            headers=headers or self.key(),
        )

    def added(self, page: dict[str, Any]) -> dict[str, Any]:
        answer = self.add(page)
        assert answer.status_code == 200, answer.text
        found: dict[str, Any] = answer.json()

        return found

    def new_model(self, name: str, parsed: ParsedFile, **changes: Any) -> str:
        """A file that is added as a model of its own, whatever it looks like."""
        page = self.one(name, parsed)
        page = self.say(page, belongs_to={"kind": "new_model"}, **changes)
        model_id: str = self.added(page)["model_id"]

        return model_id

    def plates(self, model_id: str) -> dict[str, dict[str, Any]]:
        """By number."""
        found = self.client.get(f"{API}/models/{model_id}/plates").json()

        return {plate["slicer_plate_id"]: plate for plate in found["plates"]}

    def record(self, import_id: str) -> Any:
        with self.factory() as session:
            return session.get(ImportRecord, UUID(import_id))

    def library_rows(self) -> dict[str, int]:
        """How much there is of everything that a file adds to the library."""
        with self.factory() as session:
            return {
                table.__tablename__: session.scalar(select(func.count()).select_from(table)) or 0
                for table in OF_THE_LIBRARY
            }

    def stored_files(self) -> int:
        with self.factory() as session:
            return session.scalar(select(func.count()).select_from(StoredFile)) or 0

    def model_drafts(self) -> int:
        with self.factory() as session:
            return session.scalar(select(func.count()).select_from(ModelDraft)) or 0


@pytest.fixture
def incoming(
    client: TestClient, session_factory: sessionmaker[Session], fake_reader: FakeReader
) -> Iterator[Incoming]:
    yield Incoming(client, session_factory, fake_reader)

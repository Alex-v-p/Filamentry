"""Helpers of the printer history tests: named models on made-up plates. Holds no tests itself."""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from io import BytesIO
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER, ActivityEntry, ActivityFilter
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.library import service as library
from filamentry.library.contracts import NewModel, NewPart, NewRevision
from filamentry.library.records import recorded_as_demo
from tests.test_activity_sentences_support import written_out
from tests.test_printer_fixes_support import ATTEMPTS, add_model
from tests.test_printer_support import Others

type Print = dict[str, Any]


@dataclass(frozen=True)
class Comb:
    """A simple model on a plate of its own."""

    model: UUID
    revision: UUID
    plate: UUID


@dataclass(frozen=True)
class Enclosure:
    """A model with two parts that share a plate: two rails and one frame."""

    model: UUID
    rail: UUID
    frame: UUID
    plate: UUID


def _plate_of(plates: Others, model: UUID, *contents: tuple[UUID, int], name: str) -> UUID:
    plate_id = plates.add_plate(*contents, grams=("12.7",))
    plates.plates[plate_id] = replace(plates.plates[plate_id], model_id=model, name=name)

    return plate_id


@pytest.fixture
def comb(session_factory: sessionmaker[Session], plates: Others) -> Comb:
    model, revision = add_model(session_factory, "Cable comb")

    return Comb(model, revision, _plate_of(plates, model, (revision, 3), name="Plate 1"))


@pytest.fixture
def sample_comb(session_factory: sessionmaker[Session], plates: Others) -> Comb:
    """A model that came with the demo data, which a recorded print can be of."""
    with recorded_as_demo(utc_now()):
        model, revision = add_model(session_factory, "Cable comb")

    return Comb(model, revision, _plate_of(plates, model, (revision, 3), name="Plate 1"))


@pytest.fixture
def enclosure(session_factory: sessionmaker[Session], plates: Others) -> Enclosure:
    with unit_of_work(session_factory) as session:
        model = library.create_model(session, OWNER, NewModel("NAS enclosure")).model_id
        rail = library.add_part(session, OWNER, NewPart(model, "Rail", 2))
        frame = library.add_part(session, OWNER, NewPart(model, "Frame"))
        rail_1 = library.add_revision(session, OWNER, NewRevision(rail, "1"))
        frame_1 = library.add_revision(session, OWNER, NewRevision(frame, "1"))

    plate = _plate_of(plates, model, (rail_1, 2), (frame_1, 1), name="Plate 05")

    return Enclosure(model, rail_1, frame_1, plate)


def history_of(factory: sessionmaker[Session], item: UUID | str | Print) -> list[ActivityEntry]:
    """Everything linked to one item, oldest first."""
    item_id = item["id"] if isinstance(item, dict) else item

    with factory() as session:
        entries, _ = activity.list_events(
            session, ActivityFilter(item_ids=(UUID(str(item_id)),)), limit=50
        )

    return sorted(entries, key=lambda entry: (entry.recorded_at, entry.id))


def last_of(factory: sessionmaker[Session], item: UUID | str | Print) -> ActivityEntry:
    return history_of(factory, item)[-1]


def reads(entry: ActivityEntry) -> tuple[str, str]:
    return written_out(entry.sentence), written_out(entry.detail)


def own_texts(entry: ActivityEntry) -> Mapping[UUID, tuple[str, str]]:
    """What the items show in their own history, for those that have words of their own."""
    return {
        item.id: (written_out(item.sentence), written_out(item.detail))
        for item in entry.items
        if item.sentence
    }


def change(client: TestClient, attempt: Print, path: str, **body: Any) -> Print:
    """Changes a print and returns it as it is now."""
    method = client.put if path in ("match", "contents") else client.post
    response = method(
        f"{ATTEMPTS}/{attempt['id']}/{path}", json={"version": attempt["version"], **body}
    )
    assert response.status_code == 200, response.text
    changed: Print = response.json()

    return changed


def add_photo(client: TestClient, attempt: Print, content: bytes = b"synthetic") -> Print:
    response = client.put(
        f"/api/v1/printer/uploads/attempts/{attempt['id']}/photo",
        data={"version": attempt["version"]},
        files={"photo": ("a.png", BytesIO(b"\x89PNG\r\n\x1a\n" + content))},
    )
    assert response.status_code == 200, response.text
    changed: Print = response.json()

    return changed


def counts(revision: UUID, good: int, failed: int, fit: str | None = None) -> dict[str, Any]:
    return {"revision_id": str(revision), "good": good, "failed": failed, "fit": fit}

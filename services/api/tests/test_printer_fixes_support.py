"""Helpers of the printer fixes tests. Spools and library are real, only the plates are made up."""

from collections.abc import Iterator
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.activity.models import ActivityRecord
from filamentry.core.database import unit_of_work
from filamentry.imports import service as imports
from filamentry.library import service as library
from filamentry.library.contracts import NewModel, NewRevision
from filamentry.spools import service as spools
from tests.test_printer_support import Others
from tests.test_spools_support import add_spool

ATTEMPTS = "/api/v1/printer/attempts"


@pytest.fixture
def plates(monkeypatch: pytest.MonkeyPatch) -> Iterator[Others]:
    """Made-up plates. Every other module is the real one."""
    made_up = Others()
    monkeypatch.setattr(
        imports,
        "plate_requirements",
        lambda session, ids: {i: made_up.plates[i] for i in ids if i in made_up.plates},
    )
    monkeypatch.setattr(imports, "match_candidates", lambda session, hint: [])
    yield made_up


@pytest.fixture
def black_b(session_factory: sessionmaker[Session]) -> UUID:
    """A spool with 158 g left."""
    with unit_of_work(session_factory) as session:
        return add_spool(session)


@pytest.fixture
def white(session_factory: sessionmaker[Session]) -> UUID:
    with unit_of_work(session_factory) as session:
        return add_spool(session, "White", 158)


def add_model(factory: sessionmaker[Session], name: str = "Drive rail") -> tuple[UUID, UUID]:
    """A simple model with one revision: (model, revision)."""
    with unit_of_work(factory) as session:
        created = library.create_model(session, OWNER, NewModel(name))
        revision_id = library.add_revision(session, OWNER, NewRevision(created.part_id, "a"))

        return created.model_id, revision_id


def log_print(client: TestClient, **body: Any) -> dict[str, Any]:
    """A print from the day after the spools were weighed."""
    times = {"started_at": "2026-01-16T10:00:00Z", "ended_at": "2026-01-16T12:00:00Z"}
    response = client.post(
        ATTEMPTS,
        json={"status": "finished", **times, **body},
        headers={"Idempotency-Key": str(uuid4())},
    )
    assert response.status_code == 201, response.text
    attempt: dict[str, Any] = response.json()

    return attempt


def confirm(client: TestClient, attempt: dict[str, Any], **body: Any) -> Any:
    """Always a new key: the owner presses the button again, or on another device."""
    return client.post(
        f"{ATTEMPTS}/{attempt['id']}/confirm",
        json={"version": attempt["version"], **body},
        headers={"Idempotency-Key": str(uuid4())},
    )


def shown(answer: dict[str, Any]) -> dict[str, Any]:
    """The print in an answer, without what only the answer to a change has."""
    return {name: value for name, value in answer.items() if name != "undo_id"}


def line(spool_id: UUID | None, grams: str | None, **more: Any) -> dict[str, Any]:
    return {"spool_id": spool_id and str(spool_id), "channel": 1, "grams": grams, **more}


def left_on(factory: sessionmaker[Session], spool_id: UUID) -> object:
    with factory() as session:
        return spools.list_stock(session, [spool_id])[0].net_g


def actions_of(factory: sessionmaker[Session], attempt: dict[str, Any]) -> list[str]:
    """The history of one print, oldest first."""
    with factory() as session:
        return list(
            session.scalars(
                select(ActivityRecord.action)
                .where(ActivityRecord.target_id == UUID(attempt["id"]))
                .order_by(ActivityRecord.id)
            )
        )

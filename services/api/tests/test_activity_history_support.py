"""Recording entries at a chosen time, and asking the routes about them."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity import service
from filamentry.activity.contracts import ActivityEvent
from filamentry.core.correlation import correlation
from filamentry.core.database import unit_of_work
from filamentry.core.undo import UndoRegistry

Factory = sessionmaker[Session]

ACTIVITY = "/api/v1/activity"


def record(factory: Factory, *events: ActivityEvent, task: str | None = None) -> list[UUID]:
    """One request: its entries share a correlation ID."""
    with correlation(task), unit_of_work(factory) as session:
        return [service.record(session, event) for event in events]


def ask(client: TestClient, path: str = "", **filters: Any) -> Any:
    answer = client.get(f"{ACTIVITY}{path}", params=filters)
    assert answer.status_code == 200, answer.text

    return answer.json()


def entry(client: TestClient, event_id: UUID) -> Any:
    return ask(client, f"/{event_id}")["event"]


def utc(text: str) -> datetime:
    return datetime.fromisoformat(f"{text}+00:00")


@contextmanager
def registered(client: TestClient, registry: UndoRegistry) -> Iterator[None]:
    """The application goes by this registry instead of its own."""
    app = client.app
    assert isinstance(app, FastAPI)
    own = app.state.undo_registry
    app.state.undo_registry = registry

    try:
        yield
    finally:
        app.state.undo_registry = own

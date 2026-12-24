"""Shared by the tests of the planner's settings record. Holds no tests itself."""

from datetime import datetime, time, timedelta
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from filamentry.core.clock import local_timezone, utc_now
from filamentry.planner import stored_dates

SETTINGS = "/api/v1/planner/settings"
DATES = "/api/v1/planner/dates"
UNDO = "/api/v1/planner/undo"


def line(start: str, end: str) -> dict[str, str]:
    return {"start": start, "end": end}


def read(client: TestClient) -> dict[str, Any]:
    settings: dict[str, Any] = client.get(SETTINGS).json()

    return settings


def request_for(current: dict[str, Any], **changes: Any) -> dict[str, Any]:
    """The whole record as it was read, with these changes."""
    return {**current, **changes}


def save(client: TestClient, key: str | None = None, **changes: Any) -> Any:
    headers = {"Idempotency-Key": key or str(uuid4())}

    return client.put(SETTINGS, json=request_for(read(client), **changes), headers=headers)


def saved(client: TestClient, **changes: Any) -> dict[str, Any]:
    response = save(client, **changes)
    assert response.status_code == 200, response.text

    result: dict[str, Any] = response.json()

    return result


def undo(client: TestClient, event_id: str) -> dict[str, Any]:
    response = client.post(f"{UNDO}/{event_id}")
    assert response.status_code == 200, response.text

    done: dict[str, Any] = response.json()

    return done


def days_ahead(days: int) -> str:
    today = utc_now().astimezone(local_timezone()).date()

    return (today + timedelta(days=days)).isoformat()


def set_clock(monkeypatch: pytest.MonkeyPatch, days: int, clock_time: str = "12:00") -> None:
    """The planner's clock, this many days from today."""
    day = utc_now().astimezone(local_timezone()).date() + timedelta(days=days)
    moment = datetime.combine(day, time.fromisoformat(clock_time), local_timezone())
    monkeypatch.setattr(stored_dates, "local_now", lambda _: moment)


def away(first: int, last: int, **changes: Any) -> dict[str, Any]:
    return {
        "kind": "away",
        "first_day": days_ahead(first),
        "from_time": "09:00",
        "last_day": days_ahead(last),
        "until_time": "20:00",
        **changes,
    }


def history(client: TestClient) -> list[dict[str, Any]]:
    """Newest first."""
    entries: list[dict[str, Any]] = client.get("/api/v1/activity").json()["items"]

    return entries

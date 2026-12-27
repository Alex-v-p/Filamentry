"""Loading the demo data in the background: asked for at setup or in Settings, all or nothing."""

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity import service as activity
from filamentry.activity.contracts import ActivityFilter
from filamentry.auth import service as auth
from filamentry.core.database import unit_of_work
from filamentry.core.jobs import Job, JobRegistry, run_next_job
from filamentry.core.settings import get_settings
from filamentry.demo import jobs, seed
from filamentry.library.models import Model
from filamentry.main import create_app
from filamentry.spools.models import Spool
from tests.conftest import SavingClient

pytestmark = pytest.mark.postgres

Factory = sessionmaker[Session]

PASSWORD = "synthetic-password"
SETUP_CODE = "synthetic-setup-code"


def run_jobs(factory: Factory) -> None:
    """Only those of this module; the pictures of the samples wait."""
    registry = JobRegistry()
    jobs.register(registry)

    while run_next_job(factory, registry):
        pass


def demo(client: TestClient) -> dict[str, Any]:
    state: dict[str, Any] = client.get("/api/v1/demo").json()

    return state


def sentences(factory: Factory, *actions: str) -> list[str]:
    with factory() as session:
        entries, _ = activity.list_events(session, ActivityFilter(actions=actions), limit=20)

    return [entry.summary for entry in entries]


def test_it_is_loaded_by_the_worker_once(client: TestClient, session_factory: Factory) -> None:
    assert (demo(client)["state"], demo(client)["models_total"]) == ("none", 13)

    assert client.post("/api/v1/demo/load").json()["state"] == "loading"
    # Pressed on another device too.
    assert client.post("/api/v1/demo/load").json()["state"] == "loading"
    assert client.get("/api/v1/demo/removal").json()["code"] == "demo_is_loading"

    run_jobs(session_factory)

    now = demo(client)
    assert (now["state"], now["models_done"], now["problem"]) == ("loaded", 13, None)
    assert client.get("/api/v1/printer/demo-state").json()["demo_data_loaded"]
    assert client.post("/api/v1/demo/load").json()["code"] == "demo_already_loaded"
    assert sentences(session_factory, "demo.loaded") == [
        "Loaded the demo data\n13 models and 7 spools."
    ]

    with session_factory() as session:
        assert session.scalar(select(func.count()).where(Job.kind == "demo.load")) == 1


def test_a_failure_takes_away_what_was_added_and_can_be_tried_again(
    client: TestClient, session_factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fails(*_: object) -> None:
        raise RuntimeError("marker-secret")

    client.post("/api/v1/demo/load")

    with monkeypatch.context() as patch:
        patch.setattr(seed, "_add_saved_search", fails)
        run_jobs(session_factory)

    now = demo(client)
    assert now["state"] == "none"
    assert now["problem"]
    assert "marker" not in now["problem"]

    with session_factory() as session:
        assert session.scalar(select(func.count(Model.id))) == 0
        assert session.scalar(select(func.count(Spool.id))) == 0

    client.post("/api/v1/demo/load")
    run_jobs(session_factory)
    assert demo(client)["state"] == "loaded"


def test_own_hours_stay_and_that_is_told(client: TestClient, session_factory: Factory) -> None:
    before = client.get("/api/v1/planner/settings").json()
    mine = {**before, "weekday_hours": [{"start": "19:00", "end": "21:00"}]}
    saved = client.put("/api/v1/planner/settings", json=mine)
    assert saved.status_code == 200, saved.text

    client.post("/api/v1/demo/load")
    run_jobs(session_factory)

    assert demo(client)["differences"] == ["Your hours stay. The sample hours weren’t loaded."]

    assert client.get("/api/v1/planner/settings").json()["weekday_hours"] == [
        {"start": "19:00", "end": "21:00"}
    ]


# --- At setup -------------------------------------------------------------------------------------


@pytest.fixture
def device(session_factory: Factory, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("FILAMENTRY_AUTH_ENABLED", "true")
    monkeypatch.setenv("FILAMENTRY_AUTH_SETUP_TOKEN", SETUP_CODE)
    get_settings.cache_clear()
    headers = {"Origin": "https://testserver"}

    with SavingClient(create_app(), base_url="https://testserver", headers=headers) as client:
        yield client


def set_up(client: TestClient, **more: str) -> dict[str, Any]:
    body = {"setup_token": SETUP_CODE, "password": PASSWORD, **more}
    answer = client.post("/api/v1/auth/setup", json=body)
    assert answer.status_code == 200, answer.text
    state: dict[str, Any] = answer.json()

    return state


def test_the_first_setup_can_start_with_the_demo_data(
    device: TestClient, session_factory: Factory
) -> None:
    assert device.get("/api/v1/auth/session").json()["demo_offered"]

    assert set_up(device, start_with="demo")["state"] == "signed_in"
    assert demo(device)["state"] == "loading"

    run_jobs(session_factory)

    assert demo(device)["state"] == "loaded"
    assert sentences(session_factory, "auth.password_set") == ["Set up Filamentry\nWith demo data."]
    assert sentences(session_factory, "demo.loaded") == []


def test_setup_starts_empty_unless_asked_and_a_reset_never_loads(
    device: TestClient, session_factory: Factory
) -> None:
    set_up(device)
    assert demo(device)["state"] == "none"

    with unit_of_work(session_factory) as session:
        auth.reset_password(session)

    assert not device.get("/api/v1/auth/session").json()["demo_offered"]
    set_up(device, start_with="demo")
    assert demo(device)["state"] == "none"

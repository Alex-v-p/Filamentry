"""The one answer about demo data, and which items say they are samples (D0, "Demo mark")."""

from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.alerts import service as alerts
from filamentry.alerts.contracts import AlertCategory, AlertSignal, Severity
from filamentry.core.clock import utc_now
from filamentry.core.settings import get_settings
from filamentry.printer.models import Attempt, Printer

pytestmark = pytest.mark.postgres

UseInstallation = Any


@pytest.fixture
def use_installation(monkeypatch: pytest.MonkeyPatch, client: TestClient) -> UseInstallation:
    def use(source: str, *, demo: bool = True) -> None:
        monkeypatch.delenv("FILAMENTRY_REPLAY_URL", raising=False)
        monkeypatch.delenv("FILAMENTRY_CC2_ENABLED", raising=False)
        monkeypatch.setenv("FILAMENTRY_DEMO", "true" if demo else "false")

        if source == "demo":
            monkeypatch.setenv("FILAMENTRY_REPLAY_URL", "http://replay.internal.test:8793")
        elif source == "cc2":
            monkeypatch.setenv("FILAMENTRY_CC2_ENABLED", "true")

        get_settings.cache_clear()

    return use


def _state(client: TestClient) -> dict[str, Any]:
    state: dict[str, Any] = client.get("/api/v1/printer/demo-state").json()

    return state


def _add_print(
    factory: sessionmaker[Session], *, simulated: bool, printer: Printer | None = None
) -> None:
    with factory.begin() as session:
        session.add(
            Attempt(
                printer_id=printer.id if printer else None,
                origin="manual",
                state="succeeded",
                label="Synthetic print",
                simulated=simulated,
            )
        )


@pytest.mark.parametrize(("source", "shows_marks"), [("demo", False), ("cc2", True), ("off", True)])
def test_demo_data_is_marked_unless_the_recorded_demo_is_all_there_is(
    client: TestClient, use_installation: UseInstallation, source: str, shows_marks: bool
) -> None:
    use_installation(source)

    assert _state(client) == {
        "demo_data_loaded": True,
        "printer_source": source,
        "show_demo_marks": shows_marks,
    }


@pytest.mark.parametrize("source", ["demo", "cc2", "off"])
def test_without_demo_data_nothing_is_marked(
    client: TestClient, use_installation: UseInstallation, source: str
) -> None:
    use_installation(source, demo=False)

    state = _state(client)

    assert not state["demo_data_loaded"] and not state["show_demo_marks"]


def test_a_print_of_the_owner_switches_the_marks_on_and_a_sample_print_does_not(
    client: TestClient,
    session_factory: sessionmaker[Session],
    use_installation: UseInstallation,
) -> None:
    use_installation("demo")
    _add_print(session_factory, simulated=True)
    assert not _state(client)["show_demo_marks"]

    _add_print(session_factory, simulated=False)

    assert _state(client)["show_demo_marks"]


def test_prints_and_their_printer_say_whether_they_are_samples(
    client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    with session_factory.begin() as session:
        printer = Printer(
            key="synthetic",
            provider="replay",
            display_name="Synthetic bench",
            simulated=True,
            verified_hardware=False,
            capabilities={},
        )
        session.add(printer)

    _add_print(session_factory, simulated=True, printer=printer)
    _add_print(session_factory, simulated=False)

    printers = client.get("/api/v1/printer/printers").json()["items"]
    prints = client.get("/api/v1/printer/attempts").json()["items"]

    assert [item["is_demo"] for item in printers] == [True]
    assert sorted(item["is_demo"] for item in prints) == [False, True]


@pytest.mark.parametrize("is_sample", [True, False])
def test_an_alert_says_whether_it_is_a_sample(
    client: TestClient, session_factory: sessionmaker[Session], is_sample: bool
) -> None:
    with session_factory.begin() as session:
        alerts.report(
            session,
            AlertSignal(
                finding_key="synthetic",
                incident_key="synthetic",
                category=AlertCategory.CAMERA_INTERRUPTED,
                severity=Severity.WARNING,
                title="Synthetic finding",
                detail="Synthetic detail.",
                observed_at=utc_now() - timedelta(minutes=1),
                simulated=is_sample,
            ),
        )

    (listed,) = client.get("/api/v1/alerts").json()["items"]
    detail = client.get(f"/api/v1/alerts/{listed['id']}").json()

    assert listed["is_demo"] is is_sample and detail["is_demo"] is is_sample

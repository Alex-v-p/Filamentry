"""The one answer about demo data, and which items say they are samples (D0, "Demo mark")."""

from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.alerts import service as alerts
from filamentry.alerts.contracts import AlertCategory, AlertSignal, Severity
from filamentry.core.clock import utc_now
from filamentry.core.settings import get_settings
from filamentry.printer.models import Attempt, Job, Printer
from tests.demo_loaded import demo_counts_as_loaded

pytestmark = pytest.mark.postgres

UseInstallation = Any


@pytest.fixture
def use_installation(monkeypatch: pytest.MonkeyPatch, client: TestClient) -> UseInstallation:
    def use(source: str, *, demo: bool = True) -> None:
        monkeypatch.delenv("FILAMENTRY_REPLAY_URL", raising=False)
        monkeypatch.delenv("FILAMENTRY_CC2_ENABLED", raising=False)

        if demo:
            demo_counts_as_loaded(monkeypatch)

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
    factory: sessionmaker[Session],
    *,
    simulated: bool,
    printer: Printer | None = None,
    origin: str = "observed",
    plate_id: UUID | None = None,
) -> None:
    with factory.begin() as session:
        session.add(
            Attempt(
                printer_id=printer.id if printer else None,
                origin=origin,
                plate_id=plate_id,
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


@pytest.mark.parametrize(
    ("configured", "source"), [("demo", "off"), ("cc2", "cc2"), ("off", "off")]
)
def test_without_demo_data_the_recorded_demo_is_no_source_and_the_marks_show(
    client: TestClient, use_installation: UseInstallation, configured: str, source: str
) -> None:
    """D9, "Behaviour: printer settings": after setup with an empty library it is Off."""
    use_installation(configured, demo=False)

    assert _state(client) == {
        "demo_data_loaded": False,
        "printer_source": source,
        "show_demo_marks": True,
    }


def test_an_own_print_beside_the_recorded_demo_marks_it(
    client: TestClient,
    session_factory: sessionmaker[Session],
    use_installation: UseInstallation,
) -> None:
    use_installation("demo")

    _add_print(session_factory, simulated=False)

    assert _state(client)["show_demo_marks"]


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


def _add_demo_printer(factory: sessionmaker[Session]) -> Printer:
    with factory.begin() as session:
        printer = Printer(
            key="synthetic",
            provider="replay",
            display_name="Synthetic bench",
            simulated=True,
            verified_hardware=False,
            capabilities={},
        )
        session.add(printer)

    return printer


@pytest.mark.parametrize("is_imported", [False, True])
def test_a_print_logged_by_name_on_the_demo_printer_is_the_owners_own(
    client: TestClient,
    session_factory: sessionmaker[Session],
    use_installation: UseInstallation,
    is_imported: bool,
) -> None:
    use_installation("demo")
    printer = _add_demo_printer(session_factory)

    logged = client.post(
        "/api/v1/printer/attempts",
        json={
            "status": "finished",
            "name": "Synthetic print",
            "printer_id": str(printer.id),
            "imported": is_imported,
        },
        headers={"Idempotency-Key": f"synthetic-log-{is_imported}"},
    )

    assert logged.status_code == 201
    assert logged.json()["is_demo"] is False
    assert _state(client)["show_demo_marks"]


def test_a_hand_logged_print_with_a_plate_on_the_demo_printer_is_a_sample(
    client: TestClient,
    session_factory: sessionmaker[Session],
    use_installation: UseInstallation,
) -> None:
    use_installation("demo")
    printer = _add_demo_printer(session_factory)

    _add_print(session_factory, simulated=True, printer=printer, origin="manual", plate_id=uuid4())

    (listed,) = client.get("/api/v1/printer/attempts").json()["items"]

    assert listed["is_demo"] is True
    assert not _state(client)["show_demo_marks"]


def test_a_recorded_print_merged_into_a_hand_logged_one_stays_a_sample(
    client: TestClient,
    session_factory: sessionmaker[Session],
    use_installation: UseInstallation,
) -> None:
    use_installation("demo")
    printer = _add_demo_printer(session_factory)

    with session_factory.begin() as session:
        job = Job(
            printer_id=printer.id,
            occurrence=1,
            first_seen_at=utc_now(),
            last_seen_at=utc_now(),
            last_state="completed",
        )
        session.add(job)
        session.flush()
        # What a merge leaves behind: the hand-logged record with the recorded job.
        session.add(
            Attempt(
                printer_id=printer.id,
                observed_job_id=job.id,
                origin="manual",
                state="succeeded",
                label="Synthetic print",
                simulated=True,
            )
        )

    (listed,) = client.get("/api/v1/printer/attempts").json()["items"]

    assert listed["is_demo"] is True
    assert not _state(client)["show_demo_marks"]


def test_prints_and_their_printer_say_whether_they_are_samples(
    client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    printer = _add_demo_printer(session_factory)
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

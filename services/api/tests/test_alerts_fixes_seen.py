"""What "seen" covers, the clock of the source and what the bell counts (I412, I413, D0)."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.alerts import service as alerts
from filamentry.alerts.contracts import AlertCategory, AlertSignal, Severity
from filamentry.core.clock import utc_now
from filamentry.core.settings import get_settings
from tests.demo_loaded import demo_counts_as_loaded
from tests.test_alerts_support import at, signal

pytestmark = pytest.mark.postgres

CAMERA = AlertCategory.CAMERA_INTERRUPTED
FINISHED = AlertCategory.PRINT_FINISHED

UseSource = Callable[[str], None]


@pytest.fixture
def use_source(monkeypatch: pytest.MonkeyPatch, client: TestClient) -> UseSource:
    def use(source: str) -> None:
        monkeypatch.delenv("FILAMENTRY_REPLAY_URL", raising=False)
        monkeypatch.delenv("FILAMENTRY_CC2_ENABLED", raising=False)

        if source == "recording":
            monkeypatch.setenv("FILAMENTRY_REPLAY_URL", "http://replay.internal.test:8793")
            demo_counts_as_loaded(monkeypatch)
        elif source == "own":
            monkeypatch.setenv("FILAMENTRY_CC2_ENABLED", "true")

        get_settings.cache_clear()

    return use


def _inbox(client: TestClient) -> list[tuple[str, str]]:
    rows = client.get("/api/v1/inbox").json()["items"]

    return [(row["title"], row["group"]) for row in rows]


def test_a_demo_alert_stands_under_also_after_the_own_ones(
    session_factory: sessionmaker[Session], client: TestClient, use_source: UseSource
) -> None:
    now = utc_now()
    use_source("own")
    _report(
        session_factory,
        signal(AlertCategory.PRINTER_FAILURE, 0, attempt_id=uuid4(), title="Demo failure"),
        signal(CAMERA, 1, title="Demo outage"),
        _own(AlertCategory.VISUAL_FAILURE, now - timedelta(minutes=5), "Own problem"),
        _own(FINISHED, now - timedelta(minutes=3), "Own finish"),
    )

    with session_factory.begin() as session:
        alerts.resolve(session, f"{CAMERA}:printer", at(9))

    # The outage ended, but a demo alert never leaves "Also" while another source is on.
    assert _inbox(client) == [
        ("Own problem", "large"),
        ("Own finish", "also"),
        ("Demo failure", "also"),
        ("Demo outage", "also"),
    ]


def test_with_only_demo_alerts_beside_an_own_printer_none_is_large(
    session_factory: sessionmaker[Session], client: TestClient, use_source: UseSource
) -> None:
    failure = signal(AlertCategory.PRINTER_FAILURE, 0, attempt_id=uuid4(), title="Demo failure")
    _report(session_factory, failure)

    use_source("own")
    assert _inbox(client) == [("Demo failure", "also")]
    # With Off they count like the others (D9).
    use_source("off")
    assert _inbox(client) == [("Demo failure", "large")]


def test_with_the_source_off_an_own_problem_goes_before_a_demo_failure(
    session_factory: sessionmaker[Session], client: TestClient, use_source: UseSource
) -> None:
    use_source("off")
    _report(
        session_factory,
        signal(AlertCategory.PRINTER_FAILURE, 0, attempt_id=uuid4(), title="Demo failure"),
        _own(AlertCategory.VISUAL_FAILURE, utc_now(), "Own problem"),
    )

    assert _inbox(client) == [("Own problem", "large"), ("Demo failure", "also")]


def _own(category: AlertCategory, observed_at: datetime, title: str) -> AlertSignal:
    attempt_id = uuid4()

    return AlertSignal(
        finding_key=str(attempt_id),
        incident_key=str(attempt_id),
        category=category,
        severity=Severity.INFO,
        title=title,
        detail="Synthetic detail.",
        observed_at=observed_at,
        attempt_id=attempt_id,
    )


def _report(factory: sessionmaker[Session], *signals: AlertSignal) -> list[str]:
    with factory.begin() as session:
        return [str(alerts.report(session, item).incident_id) for item in signals]


def _recording_is_at(factory: sessionmaker[Session], minute: float) -> None:
    with factory.begin() as session:
        alerts.note_look(session, uuid4(), recorded_at=at(minute), next_look_after_s=2)


def _alert(client: TestClient, alert_id: str) -> dict[str, Any]:
    detail: dict[str, Any] = client.get(f"/api/v1/alerts/{alert_id}").json()

    return detail


def _mark(client: TestClient, alert_id: str, new_since: str, *, seen: bool = True) -> Any:
    body = {"seen": seen, "new_since": new_since}

    return client.put(f"/api/v1/alerts/{alert_id}/seen", json=body).json()


def _titles(client: TestClient, **params: Any) -> list[str]:
    page = client.get("/api/v1/alerts", params=params).json()

    return [item["title"] for item in page["items"]]


def _bell(client: TestClient) -> tuple[int, int]:
    summary = client.get("/api/v1/alerts/summary").json()

    return summary["new_count"], summary["failures_while_muted"]


def _mark_all_seen(client: TestClient) -> None:
    client.post(
        "/api/v1/alerts/seen",
        json={"as_of": utc_now().isoformat()},
        headers={"Idempotency-Key": str(uuid4())},
    )


def test_an_old_page_or_a_retry_cannot_hide_an_outage_that_came_back(
    client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    (alert_id,) = _report(session_factory, signal(CAMERA, 0, key="camera:a"))
    shown = _alert(client, alert_id)["new_since"]
    assert not _mark(client, alert_id, shown)["is_new"]

    with session_factory.begin() as session:
        alerts.resolve(session, "camera:a", at(2))
        alerts.report(session, signal(CAMERA, 5, key="camera:a"))

    retried = _mark(client, alert_id, shown)

    assert retried["is_new"] and _bell(client) == (1, 0)
    assert not _mark(client, alert_id, retried["new_since"])["is_new"]


def test_the_request_has_to_say_what_the_owner_saw(
    client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    (alert_id,) = _report(session_factory, signal(CAMERA, 0))

    answer = client.put(f"/api/v1/alerts/{alert_id}/seen", json={"seen": True})

    assert answer.status_code == 422 and _bell(client) == (1, 0)


def test_taking_an_answer_back_leaves_an_alert_seen_that_was_seen_before(
    client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    (alert_id,) = _report(
        session_factory, signal(AlertCategory.VISUAL_FAILURE, 0, attempt_id=uuid4())
    )
    _mark(client, alert_id, _alert(client, alert_id)["new_since"])

    for answer in ("dismissed", "confirmed", None):
        detail = client.post(
            f"/api/v1/alerts/{alert_id}/answer",
            json={"answer": answer},
            headers={"Idempotency-Key": str(uuid4())},
        ).json()

    assert detail["answer"] is None and not detail["is_new"]


def test_today_of_a_demo_alert_is_the_day_of_the_recording(
    client: TestClient, session_factory: sessionmaker[Session], use_source: UseSource
) -> None:
    use_source("recording")
    _report(session_factory, signal(FINISHED, 0, attempt_id=uuid4(), title="Demo"))
    _mark_all_seen(client)

    _recording_is_at(session_factory, 90)
    assert _titles(client, today=True) == ["Demo"]

    # The next day of the recording.
    _recording_is_at(session_factory, 24 * 60)
    assert _titles(client, today=True) == []


@pytest.mark.parametrize("source", ["own", "off"])
def test_a_demo_alert_is_never_today_with_another_source(
    client: TestClient,
    session_factory: sessionmaker[Session],
    use_source: UseSource,
    source: str,
) -> None:
    use_source(source)
    _recording_is_at(session_factory, 90)
    _report(session_factory, signal(FINISHED, 0, attempt_id=uuid4(), title="Demo"))

    # Still new, so it is listed, whatever its age.
    assert _titles(client, today=True) == ["Demo"]

    _mark_all_seen(client)

    assert _titles(client, today=True) == []
    assert _titles(client) == ["Demo"]


def test_alerts_are_ordered_by_their_age_on_their_own_clock(
    client: TestClient, session_factory: sessionmaker[Session], use_source: UseSource
) -> None:
    now = utc_now()
    _recording_is_at(session_factory, 60)
    _report(
        session_factory,
        _own(FINISHED, now - timedelta(minutes=30), "Own, 30 min"),
        _own(FINISHED, now - timedelta(minutes=5), "Own, 5 min"),
        signal(FINISHED, 50, attempt_id=uuid4(), title="Demo, 10 min"),
    )

    use_source("recording")
    assert _titles(client) == ["Own, 5 min", "Demo, 10 min", "Own, 30 min"]

    use_source("own")
    assert _titles(client) == ["Own, 5 min", "Own, 30 min", "Demo, 10 min"]


def test_a_mute_ends_on_the_clock_of_the_recording(
    client: TestClient, session_factory: sessionmaker[Session], use_source: UseSource
) -> None:
    use_source("recording")
    _recording_is_at(session_factory, 0)
    _report(session_factory, signal(CAMERA, 0))

    def mute(until: datetime) -> int:
        body = {"muted": True, "until": until.isoformat(), "version": 0}

        return int(client.put("/api/v1/alerts/kinds/camera", json=body).status_code)

    assert mute(at(-1)) == 422
    assert mute(at(60)) == 200
    assert _bell(client) == (0, 0)

    _recording_is_at(session_factory, 61)
    assert _bell(client) == (1, 0)


def test_a_mute_chosen_on_the_real_clock_keeps_to_it_when_the_recording_starts(
    client: TestClient, session_factory: sessionmaker[Session], use_source: UseSource
) -> None:
    _report(session_factory, signal(CAMERA, 0))
    ahead = utc_now() + timedelta(hours=1)
    body = {"muted": True, "until": ahead.isoformat(), "version": 0}
    client.put("/api/v1/alerts/kinds/camera", json=body)

    use_source("recording")
    _recording_is_at(session_factory, 0)
    assert _bell(client) == (0, 0)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr("filamentry.alerts.sources.utc_now", lambda: ahead + timedelta(minutes=1))
        assert _bell(client) == (1, 0)


@pytest.mark.parametrize(("source", "demo_counts"), [("own", 0), ("off", 1), ("recording", 1)])
def test_the_bell_leaves_demo_alerts_out_while_an_own_printer_is_the_source(
    client: TestClient,
    session_factory: sessionmaker[Session],
    use_source: UseSource,
    source: str,
    demo_counts: int,
) -> None:
    use_source(source)
    failure = AlertCategory.PRINTER_FAILURE
    _report(
        session_factory,
        signal(CAMERA, 0),
        signal(failure, 0, attempt_id=uuid4()),
        _own(CAMERA, datetime(2026, 2, 1, tzinfo=UTC), "Own"),
    )
    client.put("/api/v1/alerts/kinds/printer_failure", json={"muted": True, "version": 0})

    assert _bell(client) == (1 + demo_counts, demo_counts)
    assert len(_titles(client)) == 2

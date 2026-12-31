"""Camera detection over HTTP: the switch per source, its refusals, the settings and their undo."""

import json
from datetime import timedelta
from typing import Any
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.ai import (
    detection_demo,
    detection_schedule,
    service,
)
from filamentry.ai.contracts import AiState, DetectionSource, TrialRunState
from filamentry.ai.models import DetectionSample, DetectionSwitch, Trial
from filamentry.ai.providers.base import ChatRequest, TimedOut
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.jobs import Lane
from filamentry.core.settings import get_settings
from filamentry.printer.contracts import CameraFrame, PrinterStatus
from filamentry.printer.models import Attempt, Printer
from filamentry.printer.observer import Observation
from tests.test_ai_detection_support import (
    MODEL,
    START,
    PictureModel,
    add_finished_trial,
    picture_of,
    turn_on,
)
from tests.test_ai_fakes import run_jobs, use_fake_ai
from tests.test_printer_support import (
    Bench,
    Others,
    bench,
    look,
    others,
    printer_settings,
    replay_requests,
)

pytestmark = pytest.mark.postgres
__all__ = ["bench", "others", "printer_settings", "replay_requests"]

BASE = "/api/v1/ai/detection"


@pytest.fixture
def own_printer(bench: Bench, others: Others, monkeypatch: pytest.MonkeyPatch) -> PictureModel:
    """An own printer that prints, with a model that reads pictures."""
    monkeypatch.setenv("FILAMENTRY_CC2_ENABLED", "true")
    model = PictureModel(monkeypatch)
    _see(bench, 0)

    return model


def _see(bench: Bench, seconds: int, status: PrinterStatus = PrinterStatus.PRINTING) -> None:
    observation = look(seconds, status, progress=0)
    at = observation.observed_at
    frame = CameraFrame(at, None, "image/png", picture_of({}, at), str(at), simulated=False)
    bench.see(observation, frame)
    detection_schedule.schedule_looks(bench.factory)
    run_jobs(bench.factory, Lane.DETECTION)


def _turn_on_now(bench: Bench) -> None:
    turn_on(bench.factory)
    detection_schedule.schedule_looks(bench.factory)


def _page(client: TestClient) -> dict[str, Any]:
    answer = client.get(f"{BASE}/page")
    assert answer.status_code == 200, answer.text
    page: dict[str, Any] = answer.json()

    return page


def _switch(client: TestClient, source: str) -> dict[str, Any]:
    switches: list[dict[str, Any]] = _page(client)["switches"]

    return next(one for one in switches if one["source"] == source)


def _turn(client: TestClient, source: str, is_on: bool, **more: Any) -> Any:
    version = _switch(client, source)["version"]
    body = {"source": source, "is_on": is_on, "version": version, **more}

    return client.put(f"{BASE}/switch", json=body)


def _save(client: TestClient, **changes: Any) -> Any:
    return client.put(f"{BASE}/settings", json={**_page(client)["settings"], **changes})


def _is_on(factory: sessionmaker[Session], source: DetectionSource) -> bool | None:
    with unit_of_work(factory) as session:
        row = session.get(DetectionSwitch, source)

        return None if row is None else row.is_on


# --- The switch of an own printer -----------------------------------------------------------------


@pytest.mark.parametrize(
    "trial",
    [
        None,
        {"is_example": True},
        {"sample": True},
        {"state": TrialRunState.RUNNING},
        {"state": TrialRunState.STOPPED},
        {"state": TrialRunState.CANCELLED},
    ],
)
def test_without_a_finished_trial_of_his_model_it_cannot_be_turned_on(
    client: TestClient,
    session_factory: sessionmaker[Session],
    own_printer: PictureModel,
    trial: dict[str, Any] | None,
) -> None:
    if trial is not None:
        add_finished_trial(session_factory, **trial)

    refused = _turn(client, "own", True)

    assert (refused.status_code, refused.json()["code"]) == (409, "trial_needed")
    assert _is_on(session_factory, DetectionSource.OWN) is None
    assert _switch(client, "own")["blocked_by"] == "trial_needed"


def test_a_deleted_trial_leaves_detection_as_it_is_until_it_is_turned_off(
    client: TestClient, session_factory: sessionmaker[Session], own_printer: PictureModel
) -> None:
    add_finished_trial(session_factory)
    turned_on = _turn(client, "own", True, sensitivity="high")

    assert turned_on.status_code == 200 and turned_on.json()["is_on"] is True
    assert _page(client)["settings"]["sensitivity"] == "high"

    with unit_of_work(session_factory) as session:
        session.delete(session.scalars(select(Trial)).one())

    assert _switch(client, "own") == {**turned_on.json(), "blocked_by": None}
    assert _turn(client, "own", False).status_code == 200
    assert _turn(client, "own", True).json()["code"] == "trial_needed"


def _ai_off(factory: sessionmaker[Session], patch: pytest.MonkeyPatch) -> None:
    with unit_of_work(factory) as session:
        service.controls(session).enabled = False


def _sample_ai(factory: sessionmaker[Session], patch: pytest.MonkeyPatch) -> None:
    use_fake_ai(patch)


def _no_picture_model(factory: sessionmaker[Session], patch: pytest.MonkeyPatch) -> None:
    patch.delenv("FILAMENTRY_AI_VISION_MODEL")
    get_settings.cache_clear()


def _unreadable_picture(factory: sessionmaker[Session], patch: pytest.MonkeyPatch) -> None:
    step = {"step": "pictures", "outcome": "failed", "reason": "ai_invalid_reply"}

    with unit_of_work(factory) as session:
        service.store_health(session, AiState.READY, None)
        service.store_test(session, [step], utc_now())


def _no_camera(factory: sessionmaker[Session], patch: pytest.MonkeyPatch) -> None:
    with unit_of_work(factory) as session:
        row = session.scalars(select(Printer)).one()
        row.capabilities = {**row.capabilities, "camera": "unsupported"}


def _no_printer(factory: sessionmaker[Session], patch: pytest.MonkeyPatch) -> None:
    patch.delenv("FILAMENTRY_CC2_ENABLED")
    get_settings.cache_clear()


@pytest.mark.parametrize(
    ("break_it", "code"),
    [
        (_ai_off, "ai_off"),
        (_sample_ai, "not_set_up"),
        (_no_picture_model, "no_picture_model"),
        (_unreadable_picture, "test_failed"),
        (_no_camera, "no_camera"),
        (_no_printer, "no_printer"),
    ],
)
def test_what_else_keeps_it_off_is_named(
    client: TestClient,
    session_factory: sessionmaker[Session],
    own_printer: PictureModel,
    monkeypatch: pytest.MonkeyPatch,
    break_it: Any,
    code: str,
) -> None:
    add_finished_trial(session_factory)
    break_it(session_factory, monkeypatch)

    assert _turn(client, "own", True).json()["code"] == code
    assert _switch(client, "own")["is_on"] is False


def test_the_same_request_twice_is_one_change_and_an_old_page_is_told(
    client: TestClient, session_factory: sessionmaker[Session], own_printer: PictureModel
) -> None:
    add_finished_trial(session_factory)
    body = {"source": "own", "is_on": True, "version": 0}
    key = {"Idempotency-Key": str(uuid4())}
    first = client.put(f"{BASE}/switch", json=body, headers=key)
    again = client.put(f"{BASE}/switch", json=body, headers=key)

    assert first.status_code == 200 and again.json() == first.json()

    late = client.put(f"{BASE}/switch", json={**body, "is_on": False})
    assert late.json()["code"] == "changed_elsewhere"


# --- The recording --------------------------------------------------------------------------------


def test_a_fresh_demo_without_ai_is_checked_and_needs_nothing(
    client: TestClient,
    session_factory: sessionmaker[Session],
    others: Others,
    replay_requests: list[httpx.Request],
) -> None:
    loop = Observation()

    for _ in range(8):
        loop.run(session_factory)
        detection_schedule.schedule_looks(session_factory)

    page = _page(client)
    this_print = page["this_print"]

    assert page["source"] == "demo"
    assert _switch(client, "demo") == {
        "source": "demo",
        "is_on": True,
        "changed_at": None,
        "blocked_by": None,
        "version": 0,
    }
    assert this_print["is_demo"] and this_print["coverage"]["percent"] == 69
    assert this_print["coverage"]["is_demo"]
    assert {alert["problem"] for alert in this_print["alerts"]} == {
        "lifted_corner",
        "loose_strands",
    }

    # The same numbers, wherever they are asked.
    alone = client.get(f"{BASE}/prints/{this_print['attempt_id']}").json()
    assert alone == this_print["coverage"]


def test_turned_off_it_stays_off_until_the_demo_was_removed(
    client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    assert _turn(client, "demo", False).json()["is_on"] is False
    assert _switch(client, "demo")["is_on"] is False
    # Without a trial.
    assert _turn(client, "demo", True).json()["is_on"] is True
    assert _turn(client, "demo", False).json()["is_on"] is False

    with unit_of_work(session_factory) as session:
        detection_demo.remove_demo(session, [])

    assert _switch(client, "demo")["is_on"] is True


def test_ai_on_or_off_says_nothing_about_the_recording(
    client: TestClient, session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    for change in (_ai_off, _sample_ai):
        change(session_factory, monkeypatch)
        before = _switch(client, "demo")
        assert before["is_on"] is True and before["blocked_by"] is None


# --- The page of an own printer -------------------------------------------------------------------


def test_the_page_shows_the_print_the_model_and_the_pictures(
    client: TestClient,
    bench: Bench,
    own_printer: PictureModel,
) -> None:
    add_finished_trial(bench.factory)
    _turn_on_now(bench)

    for seconds in (30, 60):
        _see(bench, seconds)

    page = _page(client)

    assert page["source"] == "own"
    assert page["this_print"]["name"] == "Bracket"
    assert page["this_print"]["coverage"]["checked"] == 2
    assert page["model"]["name"] == MODEL and not page["model"]["changed_since_trial"]
    assert page["recent_pictures"]["count"] == 2
    average = page["recent_pictures"]["size_bytes"] / 2
    assert page["expected_sizes"] == {
        "600": round(average * 20),
        "1800": round(average * 60),
        "7200": round(average * 240),
    }


def test_a_print_that_was_never_checked_has_no_numbers(
    client: TestClient, bench: Bench, own_printer: PictureModel
) -> None:
    _see(bench, 60)
    _see(bench, 90, PrinterStatus.FINISHED)
    (earlier,) = _page(client)["earlier_prints"]

    assert earlier["coverage"] is None
    assert _page(client)["recent_pictures"] == {"count": 0, "size_bytes": None}
    assert client.get(f"{BASE}/prints/{uuid4()}").status_code == 404


def test_try_again_adds_no_expected_picture_and_takes_the_note_away(
    client: TestClient, bench: Bench, own_printer: PictureModel
) -> None:
    def asleep(_: ChatRequest) -> str:
        raise TimedOut("slow")

    _turn_on_now(bench)
    own_printer.reply = asleep

    for seconds in (30, 60, 90):
        _see(bench, seconds)

    def note() -> Any:
        return _page(client)["model"]["not_checking_since"]

    assert note() is not None
    failed = client.post(f"{BASE}/try-again").json()
    assert failed == {"was_checked": False, "reason": "model_timeout"}
    assert note() is not None

    own_printer.reply = PictureModel.scores_in_picture
    assert client.post(f"{BASE}/try-again").json() == {"was_checked": True, "reason": None}
    assert note() is None

    coverage = _page(client)["this_print"]["coverage"]
    assert (coverage["checked"], coverage["expected"]) == (1, 3)


def test_try_again_in_a_pause_asks_nothing(
    client: TestClient, bench: Bench, own_printer: PictureModel
) -> None:
    def asleep(_: ChatRequest) -> str:
        raise TimedOut("slow")

    _turn_on_now(bench)
    own_printer.reply = asleep
    _see(bench, 30)
    asked = len(own_printer.requests)
    own_printer.reply = PictureModel.scores_in_picture
    _see(bench, 40, PrinterStatus.PAUSED)

    assert client.post(f"{BASE}/try-again").json() == {"was_checked": False, "reason": None}
    assert len(own_printer.requests) == asked
    assert _page(client)["this_print"]["coverage"]["checked"] == 0


def test_a_later_picture_never_makes_an_old_look_checked(
    client: TestClient, bench: Bench, own_printer: PictureModel
) -> None:
    def asleep(_: ChatRequest) -> str:
        raise TimedOut("slow")

    _turn_on_now(bench)
    own_printer.reply = asleep
    _see(bench, 30)

    # Nobody looked for a while, and then a picture comes in just before the next look.
    observation = look(150, progress=0)
    at = observation.observed_at
    frame = CameraFrame(at, None, "image/png", picture_of({}, at), str(at), simulated=False)
    bench.see(observation, frame)
    own_printer.reply = PictureModel.scores_in_picture

    assert client.post(f"{BASE}/try-again").json() == {"was_checked": True, "reason": None}
    assert _page(client)["this_print"]["coverage"]["checked"] == 0


def test_try_again_without_a_print_or_while_it_is_off_asks_no_model(
    client: TestClient, bench: Bench, own_printer: PictureModel
) -> None:
    assert client.post(f"{BASE}/try-again").json()["reason"] == "detection_off"

    with unit_of_work(bench.factory) as session:
        session.scalars(select(Attempt)).one().simulated = True

    assert client.post(f"{BASE}/try-again").json()["reason"] == "no_frame"
    assert own_printer.requests == []


# --- Settings and their history -------------------------------------------------------------------


@pytest.fixture
def undo_client(client: TestClient) -> TestClient:
    """The undo of the app itself, as Activity offers it."""
    assert isinstance(client.app, FastAPI)
    assert client.app.state.undo_registry.handler_for("ai.detection_changed") is not None

    return client


def _entries(client: TestClient, action: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = client.get("/api/v1/activity", params={"action": action}).json()[
        "items"
    ]

    return items


def _undo(client: TestClient, event_id: str) -> Any:
    return client.post(f"/api/v1/activity/{event_id}/undo")


def _text(entry: dict[str, Any]) -> tuple[str, str]:
    detail = entry["detail"]
    line = detail if isinstance(detail, str) else "".join(part["text"] for part in detail)

    return "".join(part.get("text", "") for part in entry["sentence"]), line


def test_a_setting_is_saved_told_and_undone(undo_client: TestClient) -> None:
    assert _page(undo_client)["settings"] == {
        "sensitivity": "normal",
        "persistence_s": 30,
        "keep_recent_s": 1800,
        "version": 1,
    }
    assert _save(undo_client, sensitivity="high").status_code == 200
    # The same values again are no change.
    assert _save(undo_client, sensitivity="high").status_code == 200
    (entry,) = _entries(undo_client, "ai.detection_changed")
    assert _text(entry) == ('Changed "Sensitivity"', "Medium to High.")

    assert _undo(undo_client, entry["id"]).status_code == 200
    assert _page(undo_client)["settings"]["sensitivity"] == "normal"


def test_an_undo_after_a_newer_change_is_refused(undo_client: TestClient) -> None:
    _save(undo_client, persistence_s=60)
    (first,) = _entries(undo_client, "ai.detection_changed")
    _save(undo_client, persistence_s=120)

    assert _undo(undo_client, first["id"]).json()["code"] == "cannot_be_undone"
    assert _page(undo_client)["settings"]["persistence_s"] == 120


def test_undoing_the_switch_never_goes_round_the_trial(
    undo_client: TestClient, session_factory: sessionmaker[Session], own_printer: PictureModel
) -> None:
    add_finished_trial(session_factory)
    _turn(undo_client, "own", True)
    _turn(undo_client, "own", False)
    entries = _entries(undo_client, "ai.detection_changed")
    assert _text(entries[0]) == ('Turned "Watch my prints" off', "On to off.")

    with unit_of_work(session_factory) as session:
        session.delete(session.scalars(select(Trial)).one())

    assert _undo(undo_client, entries[0]["id"]).json()["code"] == "trial_needed"
    assert _is_on(session_factory, DetectionSource.OWN) is False

    add_finished_trial(session_factory)
    assert _undo(undo_client, entries[0]["id"]).status_code == 200
    assert _is_on(session_factory, DetectionSource.OWN) is True


def test_a_shorter_time_that_takes_pictures_has_no_undo(
    undo_client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    with unit_of_work(session_factory) as session:
        session.add(
            DetectionSample(
                attempt_id=uuid4(),
                printer_id=uuid4(),
                slot=1,
                sampled_at=START,
                created_at=utc_now() - timedelta(minutes=20),
                status="checked",
                evidence_path="ai/evidence/a.png",
                findings={},
                sample_output=False,
                simulated=False,
            )
        )

    _save(undo_client, keep_recent_s=600)
    (entry,) = _entries(undo_client, "ai.detection_changed")

    assert _text(entry) == ('Changed "Keep recent pictures"', "30 min to 10 min.")
    assert _undo(undo_client, entry["id"]).status_code == 409


def test_no_answer_or_history_holds_what_a_model_wrote(
    undo_client: TestClient,
    bench: Bench,
    own_printer: PictureModel,
    caplog: pytest.LogCaptureFixture,
) -> None:
    marker = "synthetic-marker-7731"
    _turn_on_now(bench)
    own_printer.reply = lambda _: json.dumps({"loose_strands": marker})
    _see(bench, 30)

    assert marker not in json.dumps(_page(undo_client))
    assert marker not in undo_client.get("/api/v1/activity").text
    assert marker not in caplog.text

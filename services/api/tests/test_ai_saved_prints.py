"""Saving the pictures of one own print for a trial: asked for, bounded, and deleted for good."""

from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.ai import (
    detection_history,
    detection_undo,
    frames,
    pictures,
    retention,
    saved_prints,
)
from filamentry.ai.models import SavedPicture, SavedPrint, Trial, TrialPicture
from filamentry.core.clock import local_timezone, utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.settings import get_settings
from filamentry.printer.contracts import CameraFrame, PrinterStatus
from filamentry.printer.observer import Observation
from filamentry.storage import borrowed
from tests.test_ai_detection_support import picture_of
from tests.test_printer_support import (
    START,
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

BASE = "/api/v1/ai/saved-prints"
MB = 1_000_000


def _day(days: int) -> str:
    today = utc_now().astimezone(local_timezone()).date()

    return (today + timedelta(days=days)).isoformat()


@pytest.fixture
def own_printer(bench: Bench, others: Others, monkeypatch: pytest.MonkeyPatch) -> Bench:
    """An own printer that is idle. Detection and AI are off."""
    monkeypatch.setenv("FILAMENTRY_CC2_ENABLED", "true")
    get_settings.cache_clear()
    _see(bench, 0, PrinterStatus.IDLE)

    return bench


def _see(
    bench: Bench,
    seconds: int,
    status: PrinterStatus = PrinterStatus.PRINTING,
    *,
    size: int = 0,
    job: str = "job-1",
) -> None:
    observation = look(seconds, status, progress=0, job=job)
    at = observation.observed_at
    data = picture_of({}, at) + b"x" * size
    bench.see(observation, CameraFrame(at, None, "image/png", data, str(at), simulated=False))
    saved_prints.follow(bench.factory)


def _ask(client: TestClient, *, max_bytes: int = 100 * MB, days: int = 16) -> dict[str, Any]:
    answer = client.post(BASE, json={"max_bytes": max_bytes, "last_day": _day(days)})
    assert answer.status_code == 201, answer.text
    saved: dict[str, Any] = answer.json()

    return saved


def _items(client: TestClient) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = client.get(BASE).json()["items"]

    return items


def _files() -> list[str]:
    root = get_settings().pictures_dir

    return sorted(
        path.relative_to(root).as_posix() for path in (root / "saved").rglob("*") if path.is_file()
    )


def test_nothing_is_saved_until_the_owner_asks(client: TestClient, own_printer: Bench) -> None:
    for seconds in (30, 60, 90):
        _see(own_printer, seconds)

    assert client.get(BASE).json() == {"blocked_by": None, "items": []}
    assert _files() == []


def test_it_saves_the_next_print_and_then_turns_itself_off(
    client: TestClient, own_printer: Bench
) -> None:
    assert _ask(client)["state"] == "waiting"

    for seconds in range(30, 151, 30):
        _see(own_printer, seconds)

    (during,) = _items(client)
    assert (during["state"], during["name"], during["pictures"]) == ("saving", "Bracket", 5)

    _see(own_printer, 180, PrinterStatus.FINISHED)
    _see(own_printer, 240, job="job-2")
    _see(own_printer, 270, job="job-2")
    (after,) = _items(client)

    assert (after["state"], after["pictures"]) == ("ended", 5)
    assert len(_files()) == 5
    assert after["size_bytes"] == sum(pictures.path_of(path).stat().st_size for path in _files())


def test_a_print_that_runs_already_is_saved_from_now_on(
    client: TestClient, own_printer: Bench
) -> None:
    _see(own_printer, 30)
    own_printer.clock_ahead += timedelta(seconds=10)
    assert _ask(client)["state"] == "saving"

    saved_prints.follow(own_printer.factory)
    assert _files() == []

    _see(own_printer, 60)
    assert len(_files()) == 1


def test_saved_pictures_are_in_a_backup_and_no_cache(
    client: TestClient, own_printer: Bench
) -> None:
    _ask(client)
    _see(own_printer, 30)

    with own_printer.factory() as session:
        assert borrowed.alert_and_trial_pictures(session) == set(_files()) != set()


def test_one_picture_every_30_seconds_and_none_in_a_pause(
    client: TestClient, own_printer: Bench
) -> None:
    _ask(client)

    for seconds in (30, 40, 50, 60, 70):
        _see(own_printer, seconds)

    assert len(_files()) == 2

    for seconds in (90, 120, 150):
        _see(own_printer, seconds, PrinterStatus.PAUSED)

    assert len(_files()) == 2

    _see(own_printer, 180)
    assert len(_files()) == 3


def test_it_stops_before_the_size_is_passed(client: TestClient, own_printer: Bench) -> None:
    _ask(client, max_bytes=10 * MB)

    for seconds in (30, 60, 90, 120):
        _see(own_printer, seconds, size=4 * MB)

    (saved,) = _items(client)

    assert (saved["state"], saved["pictures"]) == ("limit", 2)
    assert saved["size_bytes"] <= 10 * MB


def test_it_stops_below_one_gigabyte_free_and_deleting_still_works(
    client: TestClient, own_printer: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    saved = _ask(client)
    _see(own_printer, 30)
    monkeypatch.setattr(saved_prints, "free_bytes", lambda: 999 * MB)
    _see(own_printer, 60)

    (stopped,) = _items(client)
    assert (stopped["state"], stopped["pictures"]) == ("disk_full", 1)

    refused = client.post(BASE, json={"last_day": _day(16)})
    assert refused.json()["code"] == "disk_full"

    assert client.post(f"{BASE}/{saved['id']}/delete").json() == {"deleted": 1}
    assert _files() == []


def test_another_source_stops_it(
    client: TestClient, own_printer: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    _ask(client)
    _see(own_printer, 30)
    monkeypatch.delenv("FILAMENTRY_CC2_ENABLED")
    get_settings.cache_clear()
    _see(own_printer, 60)

    (saved,) = _items(client)
    assert (saved["state"], saved["pictures"]) == ("stopped", 1)


def test_the_recording_is_never_saved(
    client: TestClient,
    session_factory: sessionmaker[Session],
    others: Others,
    replay_requests: list[httpx.Request],
) -> None:
    Observation().run(session_factory)
    refused = client.post(BASE, json={"last_day": _day(16)})

    assert (refused.status_code, refused.json()["code"]) == (409, "demo_pictures")
    assert client.get(BASE).json() == {"blocked_by": "demo_pictures", "items": []}


def test_without_a_printer_there_is_nothing_to_save(client: TestClient) -> None:
    assert client.post(BASE, json={"last_day": _day(16)}).json()["code"] == "no_printer"


@pytest.mark.parametrize(
    ("max_bytes", "days"), [(9 * MB, 16), (2001 * MB, 16), (100 * MB, 91), (100 * MB, -1)]
)
def test_size_and_day_have_limits(
    client: TestClient, own_printer: Bench, max_bytes: int, days: int
) -> None:
    answer = client.post(BASE, json={"max_bytes": max_bytes, "last_day": _day(days)})

    assert answer.status_code == 422
    assert _items(client) == []


def test_a_repeat_changes_nothing_and_a_second_one_is_refused(
    client: TestClient, own_printer: Bench
) -> None:
    body = {"last_day": _day(16)}
    key = {"Idempotency-Key": str(uuid4())}
    first = client.post(BASE, json=body, headers=key)

    assert client.post(BASE, json=body, headers=key).json() == first.json()
    assert client.post(BASE, json=body).json()["code"] == "already_saving"
    assert len(_items(client)) == 1


def test_delete_takes_exactly_the_pictures_of_this_print(
    client: TestClient, own_printer: Bench
) -> None:
    first = _ask(client)
    _see(own_printer, 30)
    assert client.post(f"{BASE}/{first['id']}/delete").json()["code"] == "still_saving"
    client.post(f"{BASE}/{first['id']}/stop")

    second = _ask(client)
    _see(own_printer, 60)
    _see(own_printer, 90)
    client.post(f"{BASE}/{second['id']}/stop")
    assert len(_files()) == 3

    key = {"Idempotency-Key": str(uuid4())}
    path = f"{BASE}/{second['id']}/delete"
    assert client.post(path, headers=key).json() == {"deleted": 2}
    assert client.post(path, headers=key).json() == {"deleted": 2}

    assert [item["id"] for item in _items(client)] == [first["id"]]
    assert [path.split("/")[1] for path in _files()] == [first["id"]]


def test_a_refused_deletion_leaves_every_file(
    client: TestClient, own_printer: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    saved = _ask(client)
    _see(own_printer, 30)
    client.post(f"{BASE}/{saved['id']}/stop")

    def fails(*_: object, **__: object) -> None:
        raise RuntimeError("synthetic")

    monkeypatch.setattr(detection_history, "saved_pictures_deleted", fails)

    assert client.post(f"{BASE}/{saved['id']}/delete").status_code == 500
    assert len(_files()) == 1 and _items(client)[0]["pictures"] == 1


def test_the_pictures_are_gone_on_the_chosen_day(
    client: TestClient, own_printer: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    _ask(client, days=3)
    _see(own_printer, 30)
    now = utc_now()

    monkeypatch.setattr(saved_prints, "utc_now", lambda: now + timedelta(days=2))
    retention.remove_old_frames(own_printer.factory)
    assert len(_files()) == 1

    monkeypatch.setattr(saved_prints, "utc_now", lambda: now + timedelta(days=3))
    retention.remove_old_frames(own_printer.factory)
    assert _files() == [] and _items(client) == []


def test_what_is_in_the_trial_is_counted_and_a_copy_can_be_made(
    client: TestClient, own_printer: Bench
) -> None:
    saved = _ask(client)
    _see(own_printer, 30)
    _see(own_printer, 60)

    with unit_of_work(own_printer.factory) as session:
        first, _ = saved_prints.pictures_for_trial(session, UUID(saved["id"]))
        assert first.origin == "own_printer" and first.taken_at == START + timedelta(seconds=30)
        trial = Trial(
            kind="own",
            name="Synthetic",
            status="draft",
            interval_s=30,
            sensitivity="normal",
            persistence_s=30,
        )
        session.add(trial)
        session.flush()
        session.add(
            TrialPicture(
                trial_id=trial.id,
                position=0,
                origin=first.origin,
                skipped=False,
                left_out=False,
                media_type=first.media_type,
                size_bytes=1,
                sha256=first.sha256,
                pixel_sha256=first.sha256,
            )
        )

    assert _items(client)[0]["in_trial"] == 1


def test_a_picture_that_the_camera_repeats_is_saved_once(
    client: TestClient, own_printer: Bench
) -> None:
    _ask(client)
    observation = look(30, progress=0)
    frame = CameraFrame(
        observation.observed_at, None, "image/png", picture_of({}), "same", simulated=False
    )
    own_printer.see(observation, frame)
    saved_prints.follow(own_printer.factory)
    later = look(60, progress=0)
    own_printer.see(
        later,
        CameraFrame(later.observed_at, None, "image/png", frame.data, "same", simulated=False),
    )
    saved_prints.follow(own_printer.factory)

    with unit_of_work(own_printer.factory) as session:
        (row,) = session.scalars(select(SavedPicture)).all()
        assert row.media_type in frames.RASTER_TYPES
        assert session.scalars(select(SavedPrint)).one().state == "saving"


def test_turning_it_on_or_off_is_told_and_can_be_undone(
    client: TestClient, own_printer: Bench
) -> None:
    assert isinstance(client.app, FastAPI)
    registry = client.app.state.undo_registry

    if registry.handler_for("detection.saving_turned_on") is None:
        detection_undo.register(registry)

    def undo(action: str) -> Any:
        entries = client.get("/api/v1/activity", params={"action": action}).json()["items"]

        return client.post(f"/api/v1/activity/{entries[0]['id']}/undo")

    saved = _ask(client)
    client.post(f"{BASE}/{saved['id']}/stop")
    # Turned off before a print began: nothing was saved, so nothing is listed.
    assert _items(client) == []
    assert undo("detection.saving_turned_on").status_code == 409

    assert undo("detection.saving_turned_off").status_code == 200
    assert _items(client)[0]["state"] == "waiting"
    assert undo("detection.saving_turned_on").status_code == 200
    assert _items(client) == []

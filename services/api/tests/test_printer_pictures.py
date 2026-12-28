"""When pictures are fetched, and the last one that is kept of each print (D6, "Freshness" and "The
camera picture of a print")."""

import shutil
from dataclasses import replace
from itertools import pairwise
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.alerts.contracts import AlertCategory
from filamentry.core.settings import get_settings
from filamentry.printer import frames
from filamentry.printer.contracts import CameraFrame, PrinterStatus, StretchKind
from filamentry.printer.models import Attempt, Printer, Stretch
from filamentry.printer.observer import Observation
from tests.parsing_samples import picture as photo_bytes
from tests.test_printer_support import (
    START,
    Bench,
    Others,
    attempts_of,
    bench,
    incidents_of,
    look,
    others,
    picture,
    printer_settings,
    replay_requests,
)

pytestmark = pytest.mark.postgres
__all__ = ["bench", "others", "printer_settings", "replay_requests"]

ATTEMPTS = "/api/v1/printer/attempts"


@pytest.fixture(autouse=True)
def pictures(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    folder = tmp_path / "pictures"
    monkeypatch.setenv("FILAMENTRY_PICTURES_DIR", str(folder))
    get_settings.cache_clear()

    return folder


def _kept(client: TestClient, attempt_id: UUID) -> Any:
    return client.get(f"{ATTEMPTS}/{attempt_id}/camera-picture")


def _files(folder: Path) -> list[Path]:
    return [path for path in folder.rglob("*") if path.is_file()]


# --- How often ------------------------------------------------------------------------------------


def _unwatched(
    bench: Bench, monkeypatch: pytest.MonkeyPatch, status: PrinterStatus, *seconds: int
) -> list[int]:
    """The moments at which a picture was fetched while nobody looks."""
    asked: list[int] = []

    def fetch() -> CameraFrame:
        now = round((bench.server_now() - START).total_seconds())
        asked.append(now)

        return picture(now, f"picture {now}")

    monkeypatch.setattr(bench.printer, "fetch_frame", fetch)

    for moment in seconds:
        bench.printer.next_look = look(moment, status)
        bench.clock_ahead += look(moment).observed_at - bench.server_now()
        bench.loop.run(bench.factory)

    return asked


def test_without_a_viewer_a_running_print_has_a_picture_every_half_minute(
    bench: Bench, others: Others, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked = _unwatched(bench, monkeypatch, PrinterStatus.PRINTING, *range(0, 100, 2))

    assert len(asked) == 4
    # Never more than the 30 s of the detector's looks.
    assert all(later - earlier <= 30 for earlier, later in pairwise(asked))
    assert incidents_of(bench.factory, AlertCategory.CAMERA_INTERRUPTED) == []


def test_nothing_is_fetched_while_idle_and_that_is_no_gap(
    bench: Bench, others: Others, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _unwatched(bench, monkeypatch, PrinterStatus.IDLE, 0, 60, 300, 3600) == []
    # The first picture comes in the round after the first status of the print.
    assert len(_unwatched(bench, monkeypatch, PrinterStatus.PRINTING, 3602, 3604)) == 1
    assert incidents_of(bench.factory, AlertCategory.CAMERA_INTERRUPTED) == []

    with bench.factory() as session:
        gaps = select(Stretch).where(Stretch.kind == StretchKind.CAMERA_GAP)
        assert session.scalars(gaps).all() == []


def test_pictures_go_on_until_ten_minutes_after_the_end(
    bench: Bench, others: Others, monkeypatch: pytest.MonkeyPatch
) -> None:
    _unwatched(bench, monkeypatch, PrinterStatus.PRINTING, 0)

    asked = _unwatched(bench, monkeypatch, PrinterStatus.FINISHED, 60, 300, 659, 662, 1000)
    assert asked == [60, 300, 659]


def test_a_page_that_is_open_gets_one_every_round(
    client: TestClient, bench: Bench, others: Others, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FILAMENTRY_CC2_ENABLED", "true")
    get_settings.cache_clear()
    _unwatched(bench, monkeypatch, PrinterStatus.IDLE, 0)
    assert client.get("/api/v1/printer/page").status_code == 200

    # Ten seconds after the page last asked, nobody looks any more.
    assert _unwatched(bench, monkeypatch, PrinterStatus.IDLE, 2, 4, 8, 13) == [2, 4, 8]


# --- The kept picture -----------------------------------------------------------------------------


def test_the_last_picture_stays_with_its_own_print(
    client: TestClient, bench: Bench, others: Others, pictures: Path
) -> None:
    bench.see(look(0, job="a", progress=0), picture(0, "first"))
    bench.see(look(10, job="a"), picture(10, "second"))
    bench.see(look(20, PrinterStatus.FINISHED, job="a", progress=100), picture(20, "at the end"))
    bench.see(look(600, PrinterStatus.IDLE), picture(600, "plate cleared"))
    [first] = attempts_of(bench.factory)
    assert _kept(client, first.id).content == picture(600, "plate cleared").data

    # Ten minutes after the end no picture is of that print any more.
    bench.see(look(630, PrinterStatus.IDLE), picture(630, "empty bed"))
    bench.see(look(640, job="b", progress=0), picture(640, "next print"))
    first, second = attempts_of(bench.factory)

    assert _kept(client, first.id).content == picture(600, "plate cleared").data
    assert _kept(client, second.id).content == picture(640, "next print").data
    # One file per print.
    assert len(_files(pictures)) == 2


def test_a_new_picture_does_not_change_the_version_of_the_print(
    bench: Bench, others: Others
) -> None:
    bench.see(look(0, progress=0), picture(0, "first"))
    [before] = attempts_of(bench.factory)
    bench.see(look(10), picture(10, "second"))
    [after] = attempts_of(bench.factory)

    assert after.kept_picture_name != before.kept_picture_name
    assert (after.version, after.updated_at) == (before.version, before.updated_at)


def test_clearing_the_cache_never_reaches_it(
    client: TestClient, bench: Bench, others: Others
) -> None:
    bench.see(look(0, progress=0))
    bench.see(look(10), picture(10, "first"))
    shutil.rmtree(get_settings().cache_dir)
    [attempt] = attempts_of(bench.factory)

    assert _kept(client, attempt.id).status_code == 200


def test_a_disk_that_fails_costs_the_picture_and_not_the_status(
    client: TestClient, bench: Bench, others: Others, monkeypatch: pytest.MonkeyPatch
) -> None:
    bench.see(look(0, progress=0))
    write = frames.write_atomically

    def full(path: Path, data: bytes) -> None:
        if "prints" in path.parts:
            raise OSError("No space left on device")

        write(path, data)

    monkeypatch.setattr(frames, "write_atomically", full)
    bench.see(look(10, progress=5), picture(10, "one"))
    [attempt] = attempts_of(bench.factory)

    with bench.factory() as session:
        assert session.scalars(select(Printer)).one().last_observed_at == look(10).observed_at

    missing = _kept(client, attempt.id)
    assert (missing.status_code, missing.json()["code"]) == (404, "no_camera_picture")


def test_playing_the_recording_again_replaces_no_picture(
    client: TestClient,
    session_factory: sessionmaker[Session],
    others: Others,
    replay_requests: list[httpx.Request],
) -> None:
    def play() -> list[tuple[UUID, str | None]]:
        watcher = Observation()

        for _ in range(13):
            watcher.run(session_factory)

        return [(one.id, one.kept_picture_name) for one in attempts_of(session_factory)]

    first = play()

    with session_factory.begin() as session:
        for printer in session.scalars(select(Printer)):
            printer.provider_state = {}

    assert play() == first
    assert all(name is not None for _, name in first)

    # The drawings of the recording can't run anything when they are opened by themselves.
    served = _kept(client, first[0][0])
    assert served.headers["content-type"].startswith("image/svg+xml")
    assert served.headers["content-security-policy"].startswith("sandbox")


# --- As the photo of the print --------------------------------------------------------------------


def _confirm(client: TestClient, attempt: Attempt, **body: Any) -> Any:
    return client.post(
        f"{ATTEMPTS}/{attempt.id}/confirm",
        json={"version": attempt.version, "result": "good", **body},
        headers={"Idempotency-Key": str(uuid4())},
    )


def test_the_camera_picture_can_be_the_photo(
    client: TestClient, bench: Bench, others: Others
) -> None:
    bench.see(look(0, progress=0), picture(0, "first"))
    done = replace(picture(10, "done"), data=photo_bytes())
    bench.see(look(10, PrinterStatus.FINISHED, progress=100), done)
    [attempt] = attempts_of(bench.factory)
    assert client.get(f"{ATTEMPTS}/{attempt.id}/form").json()["camera_picture"]

    saved = _confirm(client, attempt, photo={"use_camera_picture": True})
    assert saved.status_code == 200, saved.text
    photo_url = f"{ATTEMPTS}/{attempt.id}/photo"
    saved_photo = client.get(photo_url)
    assert saved_photo.status_code == 200
    assert saved_photo.headers["content-type"] == "image/webp"
    # A copy: a later picture doesn't change it.
    cleared = replace(picture(20, "cleared"), data=photo_bytes(96))
    bench.see(look(20, PrinterStatus.IDLE), cleared)

    assert client.get(photo_url).content == saved_photo.content


def test_without_a_camera_picture_it_is_refused(
    client: TestClient, bench: Bench, others: Others
) -> None:
    bench.see(look(0, progress=0))
    bench.see(look(10, PrinterStatus.FINISHED, progress=100))
    [attempt] = attempts_of(bench.factory)
    refused = _confirm(client, attempt, photo={"use_camera_picture": True})

    assert (refused.status_code, refused.json()["code"]) == (422, "no_camera_picture")

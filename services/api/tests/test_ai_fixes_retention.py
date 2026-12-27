"""Removing the detector's camera pictures. It deletes for good, so only what is due may go."""

import os
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.ai import detection_settings, frames, retention
from filamentry.ai.contracts import MissReason, SampleStatus
from filamentry.ai.models import DetectionSample
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.ids import new_id

pytestmark = pytest.mark.postgres

PICTURE = b"\x89PNG\r\n\x1a\nsynthetic"
RECORDED_AT = datetime.fromisoformat("2026-01-15T18:00:00+00:00")


def _set_age(path: Path, age: timedelta) -> None:
    then = (utc_now() - age).timestamp()
    os.utime(path, (then, then))


@dataclass
class Album:
    factory: sessionmaker[Session]
    next_slot: int = 0

    def add(self, age: timedelta, *, status: str = SampleStatus.CHECKED) -> UUID:
        """One look that was taken ``age`` ago, with its picture."""
        sample_id = new_id()
        path = frames.save("evidence", sample_id, "image/png", PICTURE)
        _set_age(frames.path_of(path), age)
        self.next_slot += 1

        with unit_of_work(self.factory) as session:
            session.add(
                DetectionSample(
                    id=sample_id,
                    attempt_id=uuid4(),
                    printer_id=uuid4(),
                    slot=self.next_slot,
                    # The recording's clock says nothing about how long a picture was kept.
                    sampled_at=RECORDED_AT,
                    created_at=utc_now() - age,
                    status=status,
                    evidence_path=path,
                    findings={},
                    sample_output=True,
                    simulated=True,
                )
            )

        return sample_id

    def on_disk(self) -> set[UUID]:
        folder = frames.path_of("ai/evidence")

        return {UUID(path.stem) for path in folder.iterdir()}

    def in_database(self) -> set[UUID]:
        with unit_of_work(self.factory) as session:
            return set(
                session.scalars(
                    select(DetectionSample.id).where(DetectionSample.evidence_path.is_not(None))
                )
            )

    def clean_up(self) -> None:
        retention.remove_old_frames(self.factory)


@pytest.fixture
def album(session_factory: sessionmaker[Session]) -> Album:
    return Album(session_factory)


def test_only_expired_pictures_go_and_a_repeat_removes_nothing_more(album: Album) -> None:
    recent = album.add(timedelta(minutes=29))
    album.add(timedelta(minutes=31))

    album.clean_up()

    assert album.on_disk() == album.in_database() == {recent}

    album.clean_up()

    assert album.on_disk() == album.in_database() == {recent}


@pytest.mark.parametrize(("keep_s", "kept"), [(600, 1), (1800, 2), (7200, 3)])
def test_the_owner_chooses_how_long(album: Album, keep_s: int, kept: int) -> None:
    for minutes in (9, 29, 119, 121):
        album.add(timedelta(minutes=minutes))

    with unit_of_work(album.factory) as session:
        detection_settings.settings(session).keep_recent_s = keep_s

    album.clean_up()

    assert len(album.on_disk()) == len(album.in_database()) == kept


def test_a_look_without_its_picture_keeps_its_result(album: Album) -> None:
    sample_id = album.add(timedelta(hours=1))
    frames.path_of(f"ai/evidence/{sample_id}.png").unlink()
    album.clean_up()

    with unit_of_work(album.factory) as session:
        sample = session.get_one(DetectionSample, sample_id)
        assert (sample.status, sample.evidence_path) == (SampleStatus.CHECKED, None)


def test_pictures_of_trials_and_of_the_printer_are_left_alone(album: Album) -> None:
    others = [
        frames.path_of(frames.save("trials/one", new_id(), "image/png", PICTURE)),
        frames.path_of("camera/printer/newest"),
    ]
    others[1].parent.mkdir(parents=True)
    others[1].write_bytes(PICTURE)

    for path in others:
        _set_age(path, timedelta(days=400))

    album.add(timedelta(days=400))
    album.clean_up()

    assert album.on_disk() == set()
    assert all(path.exists() for path in others)


def test_a_failure_before_the_database_is_done_removes_no_picture(album: Album) -> None:
    expired = album.add(timedelta(hours=2))

    def database_is_gone(_: Session) -> None:
        raise ConnectionError("synthetic")

    event.listen(album.factory, "before_commit", database_is_gone)

    with pytest.raises(ConnectionError):
        album.clean_up()

    event.remove(album.factory, "before_commit", database_is_gone)

    assert album.on_disk() == album.in_database() == {expired}

    album.clean_up()

    assert album.on_disk() == album.in_database() == set()


def test_a_file_that_cannot_be_removed_holds_up_no_other_and_goes_later(
    album: Album, monkeypatch: pytest.MonkeyPatch
) -> None:
    stuck = album.add(timedelta(hours=3))
    album.add(timedelta(hours=2))
    unlink = Path.unlink

    def refuse_one(path: Path, missing_ok: bool = False) -> None:
        if path.stem == str(stuck):
            raise PermissionError("synthetic")

        unlink(path, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", refuse_one)
    album.clean_up()

    # The app no longer offers either picture; the file that is left goes in a later round.
    assert album.in_database() == set()
    assert album.on_disk() == {stuck}

    monkeypatch.setattr(Path, "unlink", unlink)
    album.clean_up()

    assert album.on_disk() == set()


def test_a_picture_without_a_look_goes_once_it_can_no_longer_be_in_use(album: Album) -> None:
    being_stored = new_id()

    for name, age in ((being_stored, timedelta(minutes=1)), (new_id(), timedelta(hours=2))):
        _set_age(frames.path_of(frames.save("evidence", name, "image/png", PICTURE)), age)

    album.clean_up()

    assert album.on_disk() == {being_stored}


def test_only_a_look_that_nobody_will_take_is_counted_as_skipped(album: Album) -> None:
    abandoned = album.add(timedelta(minutes=11), status=SampleStatus.PENDING)
    waiting = album.add(timedelta(minutes=9), status=SampleStatus.PENDING)

    album.clean_up()

    with unit_of_work(album.factory) as session:
        first = session.get_one(DetectionSample, abandoned)
        second = session.get_one(DetectionSample, waiting)

        assert (first.status, first.reason) == (SampleStatus.MISSED, MissReason.SKIPPED)
        assert (second.status, second.reason) == (SampleStatus.PENDING, None)


def test_a_removed_picture_is_no_longer_offered(client: TestClient, album: Album) -> None:
    sample_id = album.add(timedelta(hours=2))
    url = f"/api/v1/ai/detection/samples/{sample_id}/frame"

    with unit_of_work(album.factory) as session:
        attempt_id = session.get_one(DetectionSample, sample_id).attempt_id

    def offered() -> list[bool]:
        listed = client.get(
            "/api/v1/ai/detection/samples", params={"attempt_id": str(attempt_id)}
        ).json()

        return [item["has_picture"] for item in listed["items"]]

    shown = client.get(url)

    assert offered() == [True]
    assert shown.status_code == 200 and shown.content == PICTURE
    assert "no-store" in shown.headers["cache-control"]
    assert shown.headers["content-security-policy"] == "sandbox"

    album.clean_up()

    assert offered() == [False]
    assert client.get(url).status_code == 404

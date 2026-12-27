"""Pictures that belong to an alert: how many, how long, and deleting them (D7, "Review")."""

from collections.abc import Iterator
from datetime import datetime, timedelta
from pathlib import Path
from threading import Thread
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.ai import frames
from filamentry.alerts import inbox, pictures
from filamentry.alerts import service as alerts
from filamentry.alerts.contracts import (
    AlertCategory,
    AlertPicture,
    AlertPictureOrigin,
    AlertSignal,
    CameraProblem,
    Severity,
)
from filamentry.alerts.models import AlertPicture as PictureRow
from filamentry.alerts.models import Incident
from filamentry.core.clock import utc_now
from filamentry.core.settings import get_settings
from tests.test_activity_history_support import ask

pytestmark = pytest.mark.postgres

type Factory = sessionmaker[Session]

OWN = AlertPictureOrigin.OWN_PRINTER
RECORDING = AlertPictureOrigin.RECORDING
ALERTS = "/api/v1/alerts"
DAY_S = 86_400


@pytest.fixture(autouse=True)
def without_trials() -> Iterator[None]:
    yield
    pictures._count_trial_copies = None


def _picture(at: datetime, score: float | None, origin: AlertPictureOrigin = OWN) -> AlertPicture:
    data = b"\x89PNG synthetic " + at.isoformat().encode()

    return AlertPicture(data=data, media_type="image/png", taken_at=at, origin=origin, score=score)


def _see(
    factory: Factory,
    attempt_id: UUID,
    *,
    at: datetime,
    score: float = 0.8,
    origin: AlertPictureOrigin = OWN,
) -> str:
    with factory.begin() as session:
        reported = alerts.report(
            session,
            AlertSignal(
                finding_key=f"found:{attempt_id}:{at.isoformat()}",
                incident_key=f"found:{attempt_id}",
                category=AlertCategory.VISUAL_FAILURE,
                severity=Severity.WARNING,
                title="",
                detail="",
                observed_at=at,
                attempt_id=attempt_id,
                problem=CameraProblem.LOOSE_STRANDS,
                simulated=origin is RECORDING,
                picture=_picture(at, score, origin),
            ),
        )

        return str(reported.incident_id)


def _rows(factory: Factory) -> list[PictureRow]:
    with factory() as session:
        return list(session.scalars(select(PictureRow).order_by(PictureRow.taken_at)))


def _files() -> list[Path]:
    return [path for path in (get_settings().pictures_dir / "alerts").rglob("*") if path.is_file()]


def _answer(factory: Factory, alert_id: str, value: str | None) -> None:
    with factory.begin() as session:
        inbox.answer(session, OWNER, UUID(alert_id), value=value)


def _clean_up_at(factory: Factory, monkeypatch: pytest.MonkeyPatch, now: datetime) -> None:
    with monkeypatch.context() as patch:
        patch.setattr(pictures, "utc_now", lambda: now)
        pictures.remove_old_ones(factory)


def test_ten_pictures_stay_the_first_the_newest_and_the_highest_scores(
    session_factory: Factory,
) -> None:
    attempt_id, start = uuid4(), utc_now()
    scores = [0.51, 0.9, 0.6, 0.91, 0.92, 0.93, 0.94, 0.95, 0.96, 0.97, 0.52]

    for step, score in enumerate(scores):
        _see(session_factory, attempt_id, at=start + timedelta(seconds=30 * step), score=score)

    kept = [row.score for row in _rows(session_factory)]
    # 0.6 was the lowest of those that are neither the first nor the newest.
    assert kept == [0.51, 0.9, 0.91, 0.92, 0.93, 0.94, 0.95, 0.96, 0.97, 0.52]
    assert len(_files()) == 10


def test_the_same_picture_and_a_repeated_finding_add_nothing(session_factory: Factory) -> None:
    attempt_id, start = uuid4(), utc_now()

    for _ in range(2):
        _see(session_factory, attempt_id, at=start)

    assert len(_rows(session_factory)) == len(_files()) == 1


def test_after_looks_fine_nothing_is_added_until_the_answer_changes(
    session_factory: Factory, client: TestClient
) -> None:
    attempt_id, start = uuid4(), utc_now()
    alert_id = _see(session_factory, attempt_id, at=start)
    _answer(session_factory, alert_id, "dismissed")
    _see(session_factory, attempt_id, at=start + timedelta(seconds=30))

    quiet = client.get(f"/api/v1/inbox/{alert_id}").json()
    assert (quiet["seen_in"], len(quiet["pictures"]), quiet["status"]) == (1, 1, "looks_fine")

    _answer(session_factory, alert_id, "confirmed")
    _see(session_factory, attempt_id, at=start + timedelta(seconds=60))

    counting = client.get(f"/api/v1/inbox/{alert_id}").json()
    assert (counting["seen_in"], len(counting["pictures"])) == (2, 2)
    assert (counting["group"], counting["is_new"]) == ("also", False)


def test_pictures_go_together_a_while_after_the_newest(
    session_factory: Factory, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    attempt_id, start = uuid4(), utc_now()
    newest = start + timedelta(minutes=5)

    for at in (start, newest):
        alert_id = _see(session_factory, attempt_id, at=at)

    _clean_up_at(session_factory, monkeypatch, newest + timedelta(days=7, seconds=-1))
    assert len(_files()) == 2

    _clean_up_at(session_factory, monkeypatch, newest + timedelta(days=7))

    assert _files() == []
    opened = client.get(f"/api/v1/inbox/{alert_id}").json()
    assert {picture["gone_why"] for picture in opened["pictures"]} == {"time"}
    assert (opened["seen_in"], opened["picture"]) == (2, None)
    gone = client.get(f"{ALERTS}/pictures/{opened['pictures'][0]['id']}")
    assert gone.status_code == 404


def test_i_saw_it_too_keeps_them_and_taking_it_back_leaves_a_day(
    session_factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Taken so long ago that their normal time has passed.
    alert_id = _see(session_factory, uuid4(), at=utc_now() - timedelta(days=30))
    _answer(session_factory, alert_id, "confirmed")
    _clean_up_at(session_factory, monkeypatch, utc_now() + timedelta(days=400))
    assert len(_files()) == 1

    _answer(session_factory, alert_id, None)
    _clean_up_at(session_factory, monkeypatch, utc_now() + timedelta(hours=23))
    assert len(_files()) == 1

    _clean_up_at(session_factory, monkeypatch, utc_now() + timedelta(hours=25))
    assert _files() == []


def test_pictures_of_the_recording_do_not_go_by_time(
    session_factory: Factory, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    alert_id = _see(session_factory, uuid4(), at=utc_now(), origin=RECORDING)
    _clean_up_at(session_factory, monkeypatch, utc_now() + timedelta(days=400))

    assert len(_files()) == 1
    assert client.get(f"/api/v1/inbox/{alert_id}").json()["pictures_kept_until"] is None


def test_a_shorter_time_says_first_what_goes_and_has_no_undo_when_it_did(
    session_factory: Factory, client: TestClient
) -> None:
    _see(session_factory, uuid4(), at=utc_now() - timedelta(days=3))
    start = client.get(f"{ALERTS}/picture-keeping").json()
    assert start == {"keep_pictures_s": 7 * DAY_S, "version": 0}

    url = f"{ALERTS}/picture-keeping/preview"
    assert client.get(url, params={"keep_pictures_s": DAY_S}).json() == {"alerts": 1, "pictures": 1}
    assert client.get(url).json() == {"alerts": 0, "pictures": 0}
    assert len(_files()) == 1

    longer = {"keep_pictures_s": 30 * DAY_S, "version": 0}
    assert client.put(f"{ALERTS}/picture-keeping", json=longer).json()["version"] == 1
    assert client.put(f"{ALERTS}/picture-keeping", json=longer | {"keep_pictures_s": DAY_S})
    shorter = {"keep_pictures_s": DAY_S, "version": 1}
    assert client.put(f"{ALERTS}/picture-keeping", json=shorter).status_code == 200
    assert _files() == []

    newest, first = ask(client, action="alerts.picture_keeping_changed")["items"]
    assert newest["summary"] == 'Changed "Keep pictures with an alert"\n30 days to 1 day.'
    assert newest["undo"]["reason"] == "pictures_deleted"
    assert first["summary"].endswith("7 days to 30 days.")


def test_a_longer_time_can_be_undone(client: TestClient) -> None:
    body = {"keep_pictures_s": None, "version": 0}
    client.put(f"{ALERTS}/picture-keeping", json=body)
    [entry] = ask(client, action="alerts.picture_keeping_changed")["items"]

    preview = client.get(f"/api/v1/activity/{entry['id']}/undo")
    undone = client.post(f"/api/v1/activity/{entry['id']}/undo")

    assert (preview.status_code, undone.status_code) == (200, 200), undone.text
    assert client.get(f"{ALERTS}/picture-keeping").json()["keep_pictures_s"] == 7 * DAY_S


def test_an_undo_that_would_delete_pictures_is_refused_and_says_how_many(
    session_factory: Factory, client: TestClient
) -> None:
    client.put(f"{ALERTS}/picture-keeping", json={"keep_pictures_s": 30 * DAY_S, "version": 0})
    _see(session_factory, uuid4(), at=utc_now() - timedelta(days=10))
    [entry] = ask(client, action="alerts.picture_keeping_changed")["items"]

    preview = client.get(f"/api/v1/activity/{entry['id']}/undo")
    undone = client.post(f"/api/v1/activity/{entry['id']}/undo")

    for refused in (preview, undone):
        problem = refused.json()
        assert (refused.status_code, problem["code"]) == (409, "cannot_be_undone")
        assert problem["context"]["reason"] == "pictures_would_go"
        assert (problem["context"]["alerts"], problem["context"]["pictures"]) == (1, 1)

    assert len(_files()) == 1
    assert client.get(f"{ALERTS}/picture-keeping").json()["keep_pictures_s"] == 30 * DAY_S


def test_deleting_is_for_good_and_leaves_the_alert_and_its_answer(
    session_factory: Factory, client: TestClient
) -> None:
    attempt_id, start = uuid4(), utc_now()
    _see(session_factory, attempt_id, at=start)
    alert_id = _see(session_factory, attempt_id, at=start + timedelta(seconds=30))
    _answer(session_factory, alert_id, "confirmed")
    alerts.count_trial_copies_with(lambda session, hashes: len(hashes))
    headers = {"Idempotency-Key": str(uuid4())}

    for _ in range(2):
        deleted = client.post(f"{ALERTS}/{alert_id}/pictures/delete", headers=headers)
        assert deleted.json() == {"deleted": 2, "in_trial": 2}

    again = client.post(f"{ALERTS}/{alert_id}/pictures/delete")
    assert again.json()["deleted"] == 0
    # The alert still grows, and nothing more is saved for it.
    _see(session_factory, attempt_id, at=start + timedelta(seconds=60))

    assert _files() == []
    opened = client.get(f"/api/v1/inbox/{alert_id}").json()
    assert (opened["status"], opened["seen_in"]) == ("saw_it_too", 3)
    [entry] = ask(client, action="alert.pictures_deleted")["items"]
    assert entry["summary"] == (
        "Deleted 2 pictures of the alert Possible loose strands\n"
        "The alert and your answer stay. Can't be undone: the pictures are gone."
    )
    assert entry["undo"]["reason"] == "pictures_deleted"


def test_the_next_picture_is_added_once_to_an_alert_seen_in_one(session_factory: Factory) -> None:
    start = utc_now()
    alert_id = UUID(_see(session_factory, uuid4(), at=start))

    # An older one is not "after the alert", and only the first that follows is.
    for seconds in (-30, 30, 60):
        with session_factory.begin() as session:
            later = _picture(start + timedelta(seconds=seconds), None)
            alerts.add_picture(session, alert_id, later)

    [_, after] = _rows(session_factory)
    assert (after.finding_id, after.taken_at) == (None, start + timedelta(seconds=30))


def test_a_trial_gets_copies_with_their_origin(session_factory: Factory) -> None:
    alert_id = _see(session_factory, uuid4(), at=utc_now(), origin=RECORDING)

    with session_factory() as session:
        [copied] = alerts.pictures_for_trial(session, UUID(alert_id))

    assert copied.origin is RECORDING and copied.data.startswith(b"\x89PNG")


def test_files_without_a_row_are_cleaned_up_and_young_ones_are_not(
    session_factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    _see(session_factory, uuid4(), at=utc_now())
    lost = get_settings().pictures_dir / "alerts" / str(uuid4()) / "lost"
    lost.parent.mkdir(parents=True)
    lost.write_bytes(b"synthetic")

    pictures.remove_old_ones(session_factory)
    assert len(_files()) == 2

    _clean_up_at(session_factory, monkeypatch, utc_now() + timedelta(minutes=11))
    assert len(_files()) == 1 and not lost.exists()


def test_pictures_from_before_a_restore_stay_for_the_data_from_before_it(
    session_factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    too_old = utc_now() - timedelta(days=8)
    _see(session_factory, uuid4(), at=too_old)
    lost = get_settings().pictures_dir / "alerts" / str(uuid4()) / "of-the-other-data"
    lost.parent.mkdir(parents=True)
    lost.write_bytes(b"synthetic")
    frames.keep_older_pictures()

    later = utc_now() + timedelta(minutes=11)
    _clean_up_at(session_factory, monkeypatch, later)
    [row] = _rows(session_factory)
    assert row.gone_at is not None and len(_files()) == 2

    # After the next good backup.
    frames.let_go_of_older_pictures()
    _clean_up_at(session_factory, monkeypatch, later)
    assert _files() == []


def test_a_disk_that_fails_costs_the_picture_not_the_alert(
    session_factory: Factory, client: TestClient
) -> None:
    (get_settings().pictures_dir / "alerts").write_text("not a folder")
    alert_id = _see(session_factory, uuid4(), at=utc_now())

    assert client.get(f"/api/v1/inbox/{alert_id}").json()["pictures"] == []


def test_a_drawing_may_never_run_and_only_comes_from_the_recording(
    session_factory: Factory, client: TestClient
) -> None:
    drawing = b"<svg xmlns='http://www.w3.org/2000/svg'></svg>"

    for origin in (OWN, RECORDING):
        at = utc_now()
        with session_factory.begin() as session:
            alerts.report(
                session,
                AlertSignal(
                    finding_key=origin,
                    incident_key=origin,
                    category=AlertCategory.VISUAL_FAILURE,
                    severity=Severity.WARNING,
                    title="",
                    detail="",
                    observed_at=at,
                    problem=CameraProblem.LIFTED_CORNER,
                    picture=AlertPicture(drawing, "image/svg+xml", at, origin),
                ),
            )

    [row] = _rows(session_factory)
    assert row.origin == RECORDING
    shown = client.get(f"{ALERTS}/pictures/{row.id}")
    assert shown.content == drawing
    assert "sandbox" in shown.headers["Content-Security-Policy"]
    assert shown.headers["Cache-Control"] == "private, no-store"


def test_an_answer_and_a_new_finding_at_the_same_moment_both_count(
    session_factory: Factory,
) -> None:
    attempt_id, start = uuid4(), utc_now()
    alert_id = _see(session_factory, attempt_id, at=start)
    finding = Thread(
        target=lambda: _see(session_factory, attempt_id, at=start + timedelta(seconds=30))
    )

    with session_factory.begin() as session:
        inbox.answer(session, OWNER, UUID(alert_id), value="dismissed")
        finding.start()
        finding.join(timeout=0.5)
        # It waits for the answer, so it can't slip in behind it.
        assert finding.is_alive()

    finding.join(timeout=10)

    with session_factory() as session:
        incident = session.get_one(Incident, UUID(alert_id))
        assert (incident.answer, incident.closed_by) == ("dismissed", "owner")

    assert len(_rows(session_factory)) == 1

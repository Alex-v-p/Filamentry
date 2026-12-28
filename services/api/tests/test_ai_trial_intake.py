"""Which pictures may be in a trial of the owner: one test per way in (D7, criterion 33)."""

import ast
import io
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import func, select

import filamentry
from filamentry.ai import pictures, trial_intake, trial_page, trial_runs
from filamentry.ai.models import Trial, TrialPicture
from filamentry.ai.pictures import PictureOrigin
from filamentry.alerts.contracts import AlertPictureOrigin
from filamentry.core import disk
from filamentry.core.database import unit_of_work
from tests.test_ai_trial_support import (
    TRIAL,
    UPLOADS,
    Factory,
    OwnersModel,
    alert_with_pictures,
    at,
    files,
    ids,
    image,
    label,
    new_trial,
    own_trial,
    page,
    rows,
    sample_file,
    saved_print,
    upload,
)
from tests.test_printer_support import _handover_adapter

SVG = _handover_adapter().frame(5)[1]


def _count(factory: Factory) -> int:
    with factory() as session:
        return session.scalar(select(func.count()).select_from(TrialPicture)) or 0


# ── The gate ────────────────────────────────────────────────────────────────────────────────────
def test_only_the_gate_adds_a_picture() -> None:
    """Looks through the whole app for another place that makes the row or writes the table."""
    makers = set()

    for path in Path(filamentry.__file__).parent.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if not isinstance(node, ast.Call):
                continue

            called = ast.unparse(node.func).split(".")[-1]
            names = {ast.unparse(one).split(".")[0] for one in node.args}

            # ``trial_figures`` has a picture without a database under the same name.
            if called == "TrialPicture" or (called == "insert" and "TrialPicture" in names):
                makers.add(path.name)

    assert makers == {"trial_intake.py"}


@pytest.mark.parametrize("origin", [PictureOrigin.RECORDING, PictureOrigin.SAMPLE_SET])
def test_a_picture_of_the_app_is_refused_by_its_origin_alone(origin: PictureOrigin) -> None:
    unknown = trial_intake.read_copy(image(1), origin, datetime(2026, 1, 1, tzinfo=UTC))

    assert unknown.refused == "demo_picture"


# ── Upload ──────────────────────────────────────────────────────────────────────────────────────
def _resaved(data: bytes) -> bytes:
    stored = io.BytesIO()

    with Image.open(io.BytesIO(data)) as shown:
        shown.convert("RGB").save(stored, "PNG", compress_level=1)

    return stored.getvalue()


@pytest.mark.postgres
@pytest.mark.parametrize(
    ("data", "reason"),
    [
        (SVG, "demo_picture"),
        (sample_file(), "demo_picture"),
        (_resaved(sample_file()), "demo_picture"),
        (b"just text", "not_a_picture"),
        (b"\x89PNG\r\n\x1a\n and nothing more", "not_a_picture"),
        (b"", "not_a_picture"),
        (b"\xff\xd8\xff" + b"0" * trial_intake.MAX_PICTURE_BYTES, "too_large"),
    ],
    ids=["recording", "sample", "sample-saved-again", "text", "damaged", "empty", "too-large"],
)
def test_an_upload_that_is_not_used_says_why_and_adds_nothing(
    client: TestClient, session_factory: Factory, data: bytes, reason: str
) -> None:
    trial_id = new_trial(client)
    added = upload(client, trial_id, data)

    assert added == {"outcome": "skipped", "reason": reason, "picture_id": None}
    assert (_count(session_factory), files()) == (0, [])


@pytest.mark.postgres
def test_more_pixels_than_the_limit_are_never_unpacked(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(pictures, "MOST_PIXELS", 100)

    assert upload(client, new_trial(client), image(1))["reason"] == "not_a_picture"


@pytest.mark.postgres
def test_the_same_content_is_there_already_whatever_its_name(client: TestClient) -> None:
    trial_id = new_trial(client)
    first = upload(client, trial_id, image(1), "one.png")
    again = upload(client, trial_id, image(1), "two.png")

    assert (first["outcome"], again["outcome"]) == ("added", "already_there")
    assert again["picture_id"] == first["picture_id"]
    assert len(files()) == 1


@pytest.mark.postgres
def test_a_repeat_adds_nothing_and_another_file_with_its_key_is_refused(
    client: TestClient,
) -> None:
    """I19: the key is about this file."""
    url = f"{UPLOADS}/{new_trial(client)}/pictures"
    headers = {"Idempotency-Key": str(uuid4())}
    first, again, other = (
        client.post(url, files={"file": ("cam.png", image(number))}, headers=headers)
        for number in (1, 1, 2)
    )

    assert first.json() == again.json() and first.json()["outcome"] == "added"
    assert (other.status_code, other.json()["code"]) == (409, "idempotency_key_reused")
    assert len(files()) == 1


@pytest.mark.postgres
def test_two_pictures_of_the_same_second_the_first_is_used(client: TestClient) -> None:
    trial_id = new_trial(client)
    upload(client, trial_id, image(1, at(0)))

    assert upload(client, trial_id, image(2, at(0)))["reason"] == "same_second"


@pytest.mark.postgres
def test_a_full_trial_takes_no_more(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(trial_intake, "MAX_PICTURES", 1)
    trial_id = new_trial(client)
    upload(client, trial_id, image(1))

    assert upload(client, trial_id, image(2))["reason"] == "too_many"


@pytest.mark.postgres
def test_the_order_is_by_time_taken_and_then_by_name(client: TestClient) -> None:
    trial_id = new_trial(client)

    for number, taken_at, name in (
        (1, None, "cam-10.png"),
        (2, at(5), "later.png"),
        (3, None, "cam-2.png"),
        (4, at(1), "../../earlier.png"),
    ):
        upload(client, trial_id, image(number, taken_at), name)

    shown = rows(client, trial_id)

    assert [row["file_name"] for row in shown] == [
        "earlier.png",
        "later.png",
        "cam-2.png",
        "cam-10.png",
    ]
    assert [row["position"] for row in shown] == [0, 1, 2, 3]
    assert shown[0]["taken_at"] == "2026-01-12T18:20:30Z"
    assert page(client)["new"]["counts"]["without_time"] == 2


@pytest.mark.parametrize(
    ("written", "offset", "moment"),
    [
        ("2026:01:12 19:20:00", None, datetime(2026, 1, 12, 18, 20, tzinfo=UTC)),
        ("2026:07:12 19:20:00", None, datetime(2026, 7, 12, 17, 20, tzinfo=UTC)),
        ("2026:01:12 19:20:00", "-05:00", datetime(2026, 1, 13, 0, 20, tzinfo=UTC)),
        ("0000:00:00 00:00:00", None, None),
        ("0001:01:01 00:00:00", "+14:00", None),
        ("yesterday", None, None),
        (b"2026", None, None),
        (None, "+01:00", None),
    ],
)
def test_the_time_taken_is_read_strictly(
    written: object, offset: object, moment: datetime | None
) -> None:
    """Without a zone it is the time of the installation, Europe/Brussels."""
    assert trial_intake._moment(written, offset) == moment


@pytest.mark.parametrize(
    ("given", "kept"),
    [
        ("C:\\camera\\one.png", "one.png"),
        ("a\n\0b.png", "ab.png"),
        ("x" * 300, "x" * 200),
        ("..", None),
        (None, None),
    ],
)
def test_a_file_name_is_only_words_to_show(given: str | None, kept: str | None) -> None:
    assert trial_intake._plain_name(given) == kept


# ── An alert ────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.postgres
def test_the_pictures_of_an_own_alert_are_added_once(
    client: TestClient, session_factory: Factory
) -> None:
    alert_id = alert_with_pictures(session_factory, [image(1), image(2)])
    trial_id = new_trial(client)
    url = f"{TRIAL}/{trial_id}/pictures/from-alert"
    first = client.post(url, json={"alert_id": alert_id}).json()
    again = client.post(url, json={"alert_id": alert_id}).json()

    assert (first["added"], again["added"], again["already_there"]) == (2, 0, 2)
    assert first["picture_ids"] == ids(client, trial_id)
    assert {row["origin"] for row in rows(client, trial_id)} == {"own_printer"}
    # Undo takes exactly these away, and the pictures of the alert stay.
    client.post(f"{TRIAL}/{trial_id}/pictures/delete", json={"picture_ids": first["picture_ids"]})
    assert (files(), len(files("alerts"))) == ([], 2)


@pytest.mark.postgres
def test_a_demo_alert_is_refused_whatever_printer_is_followed(
    client: TestClient, session_factory: Factory
) -> None:
    """The picture itself isn't in the list of the app and nothing about a printer is asked."""
    alert_id = alert_with_pictures(
        session_factory, [image(1), image(2)], origin=AlertPictureOrigin.RECORDING
    )
    trial_id = new_trial(client)
    refused = client.post(f"{TRIAL}/{trial_id}/pictures/from-alert", json={"alert_id": alert_id})

    assert (refused.status_code, refused.json()["code"]) == (409, "demo_picture")
    assert (_count(session_factory), files()) == (0, [])


@pytest.mark.postgres
def test_an_alert_without_pictures_adds_nothing(client: TestClient) -> None:
    url = f"{TRIAL}/{new_trial(client)}/pictures/from-alert"
    refused = client.post(url, json={"alert_id": str(uuid4())})

    assert (refused.status_code, refused.json()["code"]) == (404, "no_pictures")


# ── A saved print ───────────────────────────────────────────────────────────────────────────────
@pytest.mark.postgres
def test_a_saved_print_goes_into_the_trial_also_with_a_full_disk(
    client: TestClient, session_factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Criterion 39. The trial keeps its copies when the saved ones are deleted."""
    saved_id = saved_print(session_factory, [image(1), image(2), image(3)])
    pictures.path_of(files("saved")[0]).unlink()
    assert page(client)["has_saved_pictures"]
    trial_id = new_trial(client)
    monkeypatch.setattr(disk, "free_bytes", lambda: 0)
    added = client.post(
        f"{TRIAL}/{trial_id}/pictures/from-saved-print", json={"saved_print_id": str(saved_id)}
    ).json()

    assert (added["added"], added["skipped"]) == (2, [{"reason": "no_longer_kept", "count": 1}])
    [saved] = client.get("/api/v1/ai/saved-prints").json()["items"]
    assert saved["in_trial"] == 2

    assert client.post(f"/api/v1/ai/saved-prints/{saved_id}/delete").status_code == 200
    assert (files("saved"), len(files())) == ([], 2)

    for picture_id in ids(client, trial_id):
        shown = client.get(f"{TRIAL}/{trial_id}/pictures/{picture_id}/file")
        assert (shown.status_code, shown.headers["content-type"]) == (200, "image/png")


@pytest.mark.postgres
def test_a_saved_print_of_the_recording_is_refused(
    client: TestClient, session_factory: Factory
) -> None:
    saved_id = saved_print(session_factory, [image(1)], origin=PictureOrigin.RECORDING)
    refused = client.post(
        f"{TRIAL}/{new_trial(client)}/pictures/from-saved-print",
        json={"saved_print_id": str(saved_id)},
    )

    assert (refused.status_code, refused.json()["code"]) == (409, "demo_picture")
    assert _count(session_factory) == 0


# ── The sample trial, other trials, a backup ────────────────────────────────────────────────────
@pytest.mark.postgres
def test_a_sample_trial_takes_nothing_and_cannot_be_changed(
    client: TestClient, session_factory: Factory
) -> None:
    trial_id = new_trial(client, "sample")
    alert_id = alert_with_pictures(session_factory, [image(1)])
    saved_id = saved_print(session_factory, [image(1)])
    [first, *_] = ids(client, trial_id)
    some = {"picture_ids": [first]}
    base = f"{TRIAL}/{trial_id}/pictures"
    answers: list[Any] = [
        client.post(f"{UPLOADS}/{trial_id}/pictures", files={"file": ("cam.png", image(1))}),
        client.post(f"{base}/from-alert", json={"alert_id": alert_id}),
        client.post(f"{base}/from-saved-print", json={"saved_print_id": str(saved_id)}),
        client.post(f"{base}/leave-out", json=some),
        client.post(f"{base}/put-back", json=some),
        client.post(f"{base}/delete", json=some),
        client.post(f"{base}/remove-new"),
        label(client, trial_id, [first], "S"),
    ]

    assert {(one.status_code, one.json()["code"]) for one in answers} == {(409, "sample_pictures")}
    assert _count(session_factory) == 640
    shown = client.get(f"{base}/{first}/file")
    assert (shown.status_code, shown.content) == (200, sample_file())


@pytest.mark.postgres
def test_a_picture_of_another_trial_refuses_the_whole_request(client: TestClient) -> None:
    sample_id = new_trial(client, "sample")
    [foreign, *_] = ids(client, sample_id)
    trial_id = own_trial(client, "SS")
    both = {"picture_ids": [*ids(client, trial_id), foreign]}

    for action in ("leave-out", "put-back", "delete"):
        refused = client.post(f"{TRIAL}/{trial_id}/pictures/{action}", json=both)
        assert (refused.status_code, refused.json()["code"]) == (404, "not_in_trial")

    assert label(client, trial_id, both["picture_ids"], "C").status_code == 404
    assert [row["label"] for row in rows(client, trial_id)] == ["loose_strands"] * 2
    assert len(files()) == 2


@pytest.mark.postgres
def test_what_a_backup_brought_back_is_looked_at_again_before_a_run(
    client: TestClient, session_factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    OwnersModel(monkeypatch)
    trial_id = own_trial(client, "SSFCCFSS" + "F" * 46)

    with unit_of_work(session_factory) as session:
        known = session.scalars(select(TrialPicture).order_by(TrialPicture.taken_at)).all()
        known[-1].sha256 = pictures.file_hash(sample_file())
        known[-2].origin = PictureOrigin.RECORDING
        # From before the origin was stored.
        known[-3].origin = "unknown"

    started = client.post(f"{TRIAL}/{trial_id}/run")

    assert (started.status_code, started.json()["total"]) == (200, 52)
    assert "owner_file" in {row["origin"] for row in rows(client, trial_id)}
    assert len(files()) == 52


@pytest.mark.postgres
def test_the_example_goes_beside_nothing_of_the_owner(session_factory: Factory) -> None:
    for _ in range(2):
        with unit_of_work(session_factory) as session:
            trial_page.load_example(session)

    with unit_of_work(session_factory) as session:
        [trial] = session.scalars(select(Trial)).all()
        assert (trial.is_example, trial.place) == (True, "result")
        assert trial_runs.blocked_by(session, trial, []) == "not_set_up"

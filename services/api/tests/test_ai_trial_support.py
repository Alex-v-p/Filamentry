"""What the tests about trials share: real little pictures, a trial of the owner, and his model.
Holds no tests itself. Synthetic pictures prove that it works, never how well a model sees."""

import io
import json
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from functools import cache
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from PIL import ExifTags, Image
from sqlalchemy.orm import Session, sessionmaker

from filamentry.ai import pictures, trial_sample
from filamentry.ai.contracts import DetectionKind, SavedPrintState
from filamentry.ai.models import SavedPicture, SavedPrint
from filamentry.ai.pictures import SAVED_FOLDER, PictureOrigin
from filamentry.ai.providers.base import ChatRequest
from filamentry.alerts import service as alerts
from filamentry.alerts.contracts import (
    AlertCategory,
    AlertPicture,
    AlertPictureOrigin,
    AlertSignal,
    CameraProblem,
    Severity,
)
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.jobs import Lane
from filamentry.core.settings import get_settings
from tests.test_ai_detection_support import PictureModel
from tests.test_ai_fakes import run_jobs

type Factory = sessionmaker[Session]

TRIAL = "/api/v1/ai/trial"
UPLOADS = "/api/v1/ai/uploads/trials"
TAKEN = datetime(2026, 1, 12, 18, 20, tzinfo=UTC)

SEES = {
    "F": {},
    "S": {"loose_strands": 0.9},
    "C": {"lifted_corner": 0.9},
}
LABELS = {
    "S": "loose_strands",
    "C": "lifted_corner",
    "M": "part_moved",
    "F": "nothing_wrong",
}


@cache
def image(number: int, taken_at: str | None = None, *, kind: str = "PNG") -> bytes:
    """Another number gives another picture. ``taken_at`` as a camera writes it."""
    colour = (number % 256, number // 256 % 256, 90)
    details = Image.Exif()

    if taken_at is not None:
        details[ExifTags.IFD.Exif] = {
            ExifTags.Base.DateTimeOriginal: taken_at,
            ExifTags.Base.OffsetTimeOriginal: "+00:00",
        }

    stored = io.BytesIO()
    Image.new("RGB", (16, 9), colour).save(stored, kind, exif=details)

    return stored.getvalue()


def at(number: int) -> str:
    """Every 30 seconds."""
    return (TAKEN + timedelta(seconds=30 * number)).strftime("%Y:%m:%d %H:%M:%S")


def new_trial(client: TestClient, kind: str = "own") -> str:
    answer = client.post(TRIAL, json={"kind": kind})
    assert answer.status_code == 201, answer.text
    trial_id: str = answer.json()["new"]["id"]

    return trial_id


def upload(
    client: TestClient, trial_id: str, data: bytes, name: str = "cam.png", **form: str
) -> dict[str, Any]:
    answer = client.post(
        f"{UPLOADS}/{trial_id}/pictures", files={"file": (name, data, "image/png")}, data=form
    )
    assert answer.status_code == 200, answer.text
    added: dict[str, Any] = answer.json()

    return added


def page(client: TestClient) -> dict[str, Any]:
    answer = client.get(TRIAL)
    assert answer.status_code == 200, answer.text
    shown: dict[str, Any] = answer.json()

    return shown


def rows(client: TestClient, trial_id: str, **query: str) -> list[dict[str, Any]]:
    answer = client.get(f"{TRIAL}/{trial_id}/pictures", params={"limit": 200, **query})
    assert answer.status_code == 200, answer.text
    items: list[dict[str, Any]] = answer.json()["items"]

    return items


def ids(client: TestClient, trial_id: str) -> list[str]:
    return [row["id"] for row in rows(client, trial_id)]


def label(client: TestClient, trial_id: str, picture_ids: Iterable[str], letter: str) -> Any:
    body = {"picture_ids": list(picture_ids), "label": LABELS.get(letter), "skipped": letter == "-"}

    return client.put(f"{TRIAL}/{trial_id}/labels", json=body)


def own_trial(client: TestClient, letters: str) -> str:
    """A trial with a picture per letter, 30 seconds apart: S, C, M and F are labels, "-" is
    skipped and "." has no label."""
    trial_id = new_trial(client)

    for number in range(len(letters)):
        assert upload(client, trial_id, image(number, at(number)))["outcome"] == "added"

    in_order = ids(client, trial_id)

    for letter in set(letters) - {"."}:
        chosen = [one for one, of in zip(in_order, letters, strict=True) if of == letter]
        assert label(client, trial_id, chosen, letter).status_code == 200

    return trial_id


class OwnersModel(PictureModel):
    """Answers by the number of the picture, and "?" is no answer in time."""

    def __init__(self, patch: pytest.MonkeyPatch) -> None:
        super().__init__(patch)
        self.seen: list[int] = []
        self.sees: Callable[[int], dict[str, float]] = lambda number: {}
        self.reply = self._by_number

    def _by_number(self, request: ChatRequest) -> str:
        with Image.open(io.BytesIO(request.pictures[0].data)) as shown:
            red, green, _ = shown.convert("RGB").getpixel((0, 0))  # type: ignore[misc]

        number = int(red) + 256 * int(green)
        self.seen.append(number)

        return answer(self.sees(number))

    def looks_at(self, letters: str) -> None:
        self.sees = lambda number: SEES[letters[number]]


def answer(found: dict[str, float]) -> str:
    return json.dumps({str(kind): found.get(kind, 0.02) for kind in DetectionKind})


def run(client: TestClient, factory: Factory, trial_id: str) -> dict[str, Any]:
    started = client.post(f"{TRIAL}/{trial_id}/run")
    assert started.status_code == 200, started.text
    run_jobs(factory, Lane.BACKGROUND)

    return page(client)


def files(folder: str = "trials") -> list[str]:
    root = get_settings().pictures_dir

    return sorted(
        path.relative_to(root).as_posix() for path in (root / folder).rglob("*") if path.is_file()
    )


# ── Other ways in ───────────────────────────────────────────────────────────────────────────────
def alert_with_pictures(
    factory: Factory,
    data: list[bytes],
    *,
    origin: AlertPictureOrigin = AlertPictureOrigin.OWN_PRINTER,
) -> str:
    attempt_id = uuid4()

    for number, one in enumerate(data):
        moment = utc_now() - timedelta(minutes=10) + timedelta(seconds=30 * number)

        with factory.begin() as session:
            reported = alerts.report(
                session,
                AlertSignal(
                    finding_key=f"found:{attempt_id}:{number}",
                    incident_key=f"found:{attempt_id}",
                    category=AlertCategory.VISUAL_FAILURE,
                    severity=Severity.WARNING,
                    title="",
                    detail="",
                    observed_at=moment,
                    attempt_id=attempt_id,
                    problem=CameraProblem.LOOSE_STRANDS,
                    simulated=origin is AlertPictureOrigin.RECORDING,
                    picture=AlertPicture(
                        data=one,
                        media_type="image/png",
                        taken_at=moment,
                        origin=origin,
                        score=0.8,
                    ),
                ),
            )

    return str(reported.incident_id)


def saved_print(
    factory: Factory,
    data: list[bytes],
    *,
    origin: PictureOrigin = PictureOrigin.OWN_PRINTER,
) -> UUID:
    with unit_of_work(factory) as session:
        saved = SavedPrint(
            printer_id=uuid4(),
            attempt_id=uuid4(),
            state=SavedPrintState.ENDED,
            max_bytes=100_000_000,
            last_day=(utc_now() + timedelta(days=16)).date(),
        )
        session.add(saved)
        session.flush()

        for number, one in enumerate(data):
            picture_id = uuid4()
            session.add(
                SavedPicture(
                    id=picture_id,
                    saved_print_id=saved.id,
                    origin=origin,
                    taken_at=TAKEN + timedelta(seconds=30 * number),
                    media_type="image/png",
                    size_bytes=len(one),
                    sha256=pictures.file_hash(one),
                    path=pictures.save(SAVED_FOLDER, saved.id, picture_id, "image/png", one),
                )
            )

        return saved.id


def sample_file(number: int = 0) -> bytes:
    return trial_sample.data_of(trial_sample.sample_pictures()[number].name)

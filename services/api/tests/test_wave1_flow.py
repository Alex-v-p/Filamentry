"""The first features together, over the real modules: files, library, filament and the replay.

Nothing is replaced except the network: the handover replay answers in process.
"""

import csv
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.alerts.contracts import AlertCategory
from filamentry.core import database
from filamentry.core.jobs import JobRegistry, Lane, run_next_job
from filamentry.imports import jobs as import_jobs
from filamentry.printer.models import Printer
from filamentry.printer.observer import Observation
from tests.test_printer_support import (
    findings_of,
    incidents_of,
    printer_settings,
    replay_requests,
)

pytestmark = pytest.mark.postgres
__all__ = ["printer_settings", "replay_requests"]

ATTEMPTS = "/api/v1/printer/attempts"
REPLAY_STEPS = 13


def _key() -> dict[str, str]:
    return {"Idempotency-Key": f"key-{uuid4()}"}


def _created(response: httpx.Response) -> dict[str, Any]:
    assert response.status_code == 201, response.text
    body: dict[str, Any] = response.json()

    return body


def _run_import_jobs(factory: sessionmaker[Session]) -> None:
    registry = JobRegistry()
    import_jobs.register(registry)

    while run_next_job(factory, registry, Lane.PARSING):
        pass


def _import(
    client: TestClient, factory: sessionmaker[Session], path: Path, **target: str
) -> dict[str, Any]:
    """Uploads one file, lets the worker read it and returns the finished import record."""
    uploaded = _created(
        client.post(
            "/api/v1/imports/uploads",
            headers=_key(),
            data=target,
            files=[("files", (path.name, path.read_bytes()))],
        )
    )
    assert uploaded["rejected"] == []
    _run_import_jobs(factory)

    record: dict[str, Any] = client.get(
        f"/api/v1/imports/records/{uploaded['records'][0]['id']}"
    ).json()
    assert (record["status"], record["reason"]) == ("done", None)

    return record


def _plates(client: TestClient, model_id: str) -> dict[str, Any]:
    found: dict[str, Any] = client.get(f"/api/v1/imports/models/{model_id}/plates").json()

    return found


def _grams(plate: dict[str, Any]) -> list[str | None]:
    return [channel["grams"] for channel in plate["channels"]]


def _add_spools(client: TestClient, fixtures: Path) -> dict[str, str]:
    """The handover inventory; returns the id per label."""
    with (fixtures / "spools.csv").open(newline="") as file:
        rows = list(csv.DictReader(file))

    return {
        row["spool"]: _created(
            client.post(
                "/api/v1/spools",
                headers=_key(),
                json={
                    "label": row["spool"],
                    "material": row["material"],
                    "colour_name": row["colour"],
                    "reading": {
                        "gross_g": row["gross_g"],
                        "tare_g": row["tare_g"],
                        # Before anything the replay recorded.
                        "measured_at": "2026-01-01T08:00:00Z",
                    },
                },
            )
        )["id"]
        for row in rows
    }


def _balances(client: TestClient) -> dict[str, str]:
    return {item["label"]: item["net_g"] for item in client.get("/api/v1/spools").json()["items"]}


EXPECTED_PLATES = {
    "unsliced.3mf": [([], None), ([], None)],
    "partial.3mf": [(["12.5"], 1800), ([], None)],
    "estimated.3mf": [(["12.5"], 1800), (["15", "5"], 3600)],
}
EXPECTED_TOTALS = {
    # A sum of which nothing is known is unknown, never 0 (D3, criterion 2).
    "unsliced.3mf": (None, None, 2, False),
    "partial.3mf": ("12.5", 1800, 1, False),
    "estimated.3mf": ("32.5", 5400, 0, True),
}
EXPECTED_READINESS = {
    "unsliced.3mf": ["no_estimate", "no_estimate"],
    "partial.3mf": ["estimated", "no_estimate"],
    "estimated.3mf": ["estimated", "estimated"],
}


@pytest.mark.parametrize("name", EXPECTED_PLATES)
def test_each_handover_archive_keeps_what_it_says_and_no_more(
    client: TestClient,
    session_factory: sessionmaker[Session],
    handover_fixtures: Path,
    name: str,
) -> None:
    record = _import(client, session_factory, handover_fixtures / "generated" / name)
    found = _plates(client, record["model_id"])
    totals = found["totals"]

    assert [(_grams(plate), plate["duration_s"]) for plate in found["plates"]] == EXPECTED_PLATES[
        name
    ]
    assert (
        totals["known_grams"],
        totals["known_duration_s"],
        totals["plates_without_grams"],
        totals["complete"],
    ) == EXPECTED_TOTALS[name]
    # The G-code inside holds only comments, so no plate counts as sliced.
    assert [plate["readiness"] for plate in found["plates"]] == EXPECTED_READINESS[name]


def test_the_replay_and_a_hand_logged_loss_keep_the_books_right(
    client: TestClient,
    session_factory: sessionmaker[Session],
    handover_fixtures: Path,
    replay_requests: list[httpx.Request],
) -> None:
    _import(client, session_factory, handover_fixtures / "generated" / "estimated.3mf")
    spools = _add_spools(client, handover_fixtures)
    weighed = _balances(client)

    for _ in range(2):
        # A restarted worker with a rewound recording: every step is delivered again.
        database.get_session_factory.cache_clear()
        database.get_engine.cache_clear()
        factory = database.get_session_factory()
        loop = Observation()

        with factory.begin() as session:
            for printer in session.scalars(select(Printer)):
                printer.provider_state = {}

        for _ in range(REPLAY_STEPS):
            loop.run(factory)

    attempts = client.get(ATTEMPTS).json()["items"]
    assert sorted(attempt["state"] for attempt in attempts) == ["failed", "succeeded"]
    assert all(attempt["simulated"] for attempt in attempts)
    assert [attempt["usage_lines"] for attempt in attempts] == [[], []]
    assert not any(attempt["usage_confirmed"] for attempt in attempts)

    (strands,) = [
        incident
        for incident in incidents_of(session_factory, AlertCategory.VISUAL_FAILURE)
        if incident.incident_key.endswith("strands-A")
    ]
    assert findings_of(session_factory, strands.id) == 2
    assert _balances(client) == weighed
    assert weighed["Black B"] == "158"

    # Plate 06 is logged by hand and fails after 44 g.
    with (handover_fixtures / "plates.csv").open(newline="") as file:
        plate_06 = next(row for row in csv.DictReader(file) if row["plate"] == "06")

    model = _created(
        client.post("/api/v1/library/models", headers=_key(), json={"name": "NAS enclosure"})
    )
    plate = _created(
        client.post(
            "/api/v1/imports/plates",
            headers=_key(),
            json={
                "model_id": model["model_id"],
                "name": plate_06["name"],
                "slicer_plate_id": plate_06["plate"],
                "channels": [{"channel": 1, "material": "PETG", "grams": plate_06["estimate_g"]}],
                "duration_s": int(plate_06["duration_s"]),
            },
        )
    )
    logged = {
        "status": "failed",
        "plate_id": plate["plate_id"],
        "started_at": "2026-02-01T08:00:00Z",
        "ended_at": "2026-02-01T10:00:00Z",
    }
    log_key = _key()
    attempt = _created(client.post(ATTEMPTS, headers=log_key, json=logged))
    assert _created(client.post(ATTEMPTS, headers=log_key, json=logged))["id"] == attempt["id"]

    usage = {
        "version": attempt["version"],
        "lines": [{"spool_id": spools["Black B"], "channel": 1, "grams": "44"}],
    }
    confirm_key = _key()

    for _ in range(2):
        confirmed = client.post(
            f"{ATTEMPTS}/{attempt['id']}/confirm", headers=confirm_key, json=usage
        )
        assert confirmed.status_code == 200, confirmed.text

    assert _balances(client) == weighed | {"Black B": "114"}
    assert client.get(ATTEMPTS).json()["total"] == 3


def test_the_sleeve_is_found_by_its_dutch_name_with_the_revision_that_fits(
    client: TestClient, session_factory: sessionmaker[Session], handover_fixtures: Path
) -> None:
    sleeve = _created(
        client.post(
            "/api/v1/library/models",
            headers=_key(),
            json={
                "name": "Split Ethernet sleeve",
                "aliases": ["wall pass-through", "muurdoorvoer", "network cable"],
                "tags": ["25 mm", "two halves", "PETG"],
            },
        )
    )
    revisions = {}

    for label, fit in (("a", "poor_fit"), ("b", "fit_confirmed")):
        revisions[label] = _created(
            client.post(
                f"/api/v1/library/parts/{sleeve['part_id']}/revisions",
                headers=_key(),
                json={"label": label},
            )
        )["id"]
        _import(
            client,
            session_factory,
            handover_fixtures / "models" / f"sleeve-{label}.stl",
            target="revision",
            revision_id=revisions[label],
        )
        plate = _created(
            client.post(
                "/api/v1/imports/plates",
                headers=_key(),
                json={
                    "model_id": sleeve["model_id"],
                    "name": f"Sleeve {label}",
                    "contents": [{"revision_id": revisions[label], "copies": 1}],
                },
            )
        )
        attempt = _created(
            client.post(
                ATTEMPTS,
                headers=_key(),
                json={"status": "finished", "plate_id": plate["plate_id"]},
            )
        )
        # The fit is given with the print and has to reach the library.
        confirmed = client.post(
            f"{ATTEMPTS}/{attempt['id']}/confirm",
            headers=_key(),
            json={
                "version": attempt["version"],
                "contents": [{"revision_id": revisions[label], "good": 1, "failed": 0, "fit": fit}],
            },
        )
        assert confirmed.status_code == 200, confirmed.text

    found = client.get("/api/v1/library/models", params={"text": "muurdoorvoer"}).json()
    (hit,) = found["items"]
    detail = client.get(f"/api/v1/library/models/{sleeve['model_id']}").json()

    assert hit["matched"] == {"alias": "muurdoorvoer"}
    assert [best["revision_label"] for best in hit["best_revisions"]] == ["b"]
    assert [(item["label"], item["fit"]) for item in detail["parts"][0]["revisions"]] == [
        ("a", "poor_fit"),
        ("b", "fit_confirmed"),
    ]

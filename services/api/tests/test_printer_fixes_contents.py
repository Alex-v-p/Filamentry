"""A finished print whose plate contents nobody knows is unknown, not zero (A61, I35, I267)."""

from dataclasses import replace
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.core.database import unit_of_work
from filamentry.library import service as library
from filamentry.library.contracts import NewPart, NewRevision, PrintOutcome
from filamentry.printer import service as printer
from tests.test_printer_fixes_support import (
    ATTEMPTS,
    add_model,
    black_b,
    confirm,
    line,
    log_print,
    plates,
)
from tests.test_printer_support import Bench, Others, bench, look, printer_settings

pytestmark = pytest.mark.postgres
__all__ = ["bench", "black_b", "plates", "printer_settings"]

MODELS = "/api/v1/library/models"


def _plate(
    plates: Others, model_id: UUID, *revisions: tuple[UUID, int], **changes: Any
) -> dict[str, str]:
    """The part of a request that names a plate of this model; without revisions: not set."""
    plate_id = plates.add_plate(*revisions, grams=("10",))
    plates.plates[plate_id] = replace(
        plates.plates[plate_id], model_id=model_id, contents_known=bool(revisions), **changes
    )

    return {"plate_id": str(plate_id)}


def _summary(client: TestClient, model_id: UUID, **filters: str) -> dict[str, Any] | None:
    items = client.get(MODELS, params=filters).json()["items"]

    return next((item for item in items if item["id"] == str(model_id)), None)


def _copies(client: TestClient, model_id: UUID) -> dict[str, Any]:
    detail = client.get(f"{MODELS}/{model_id}").json()
    copies: dict[str, Any] = detail["parts"][0]["revisions"][0]["copies"]

    return copies


def _set_contents(client: TestClient, attempt: dict[str, Any], revision: UUID, copies: int) -> Any:
    return client.put(
        f"{ATTEMPTS}/{attempt['id']}/contents",
        json={
            "version": attempt["version"],
            "contents": [{"revision_id": str(revision), "copies": copies}],
        },
    ).json()


def test_a61_a_print_with_unknown_contents_is_counted_as_unknown(
    client: TestClient, session_factory: sessionmaker[Session], plates: Others, black_b: UUID
) -> None:
    model_id, revision = add_model(session_factory)
    other_model_id, _ = add_model(session_factory, "Desk hook")
    counted = log_print(client, **_plate(plates, model_id, (revision, 4)))
    confirm(client, counted, contents=[{"revision_id": str(revision), "good": 4, "failed": 0}])

    attempt = log_print(client, **_plate(plates, model_id))
    saved = confirm(client, attempt, lines=[line(black_b, "10")]).json()

    assert (saved["contents"], saved["contents_known"]) == ([], False)

    copies = _copies(client, model_id)
    assert (copies["good"], copies["failed"]) == (None, None)
    assert (copies["confirmed_good"], copies["prints_with_unknown_contents"]) == (4, 1)
    assert _copies(client, other_model_id)["good"] == 0

    summary = _summary(client, model_id)
    assert summary is not None
    assert (summary["print_count"], summary["prints_with_unknown_contents"]) == (2, 1)

    [unknown] = client.get(f"{MODELS}/{model_id}").json()["prints_with_unknown_contents"]
    assert (unknown["attempt_id"], unknown["revision_id"]) == (attempt["id"], None)
    assert (unknown["copies_good"], unknown["plate_grams"]) == (None, "10")


def test_the_only_print_of_a_model_is_found_although_its_contents_are_unknown(
    client: TestClient, session_factory: sessionmaker[Session], plates: Others
) -> None:
    model_id, _ = add_model(session_factory)
    confirm(client, log_print(client, status="failed", **_plate(plates, model_id)))

    summary = _summary(client, model_id, last_outcome="failed", material="PLA")

    assert summary is not None
    assert (summary["print_count"], summary["last_print"]["outcome"]) == (1, "failed")
    facets = client.get("/api/v1/library/facets").json()
    assert facets["materials"] == [{"value": "PLA", "count": 1}]

    with session_factory() as session:
        context = library.model_context(session, model_id)

    [unknown] = context.prints_with_unknown_contents
    assert (unknown.outcome, unknown.material) == (PrintOutcome.FAILED, "PLA")


def test_correcting_a_failed_shared_plate_reports_its_known_total(
    client: TestClient, session_factory: sessionmaker[Session], plates: Others, black_b: UUID
) -> None:
    model_id, hood = add_model(session_factory, "Enclosure")
    with unit_of_work(session_factory) as session:
        part = library.add_part(
            session, OWNER, NewPart(model_id, "Grille", first_part_name="Front hood")
        )
        grille = library.add_revision(session, OWNER, NewRevision(part, "a"))

    attempt = log_print(client, status="failed", **_plate(plates, model_id, (hood, 1), (grille, 1)))
    result = confirm(client, attempt, result="failed", lines=[line(black_b, None)])
    assert result.status_code == 200, result.text
    before = result.json()
    result = confirm(
        client,
        before,
        result="failed",
        lines=[line(black_b, "44")],
        corrects=before["settlement_number"],
    )
    assert result.status_code == 200, result.text

    detail = client.get(f"{MODELS}/{model_id}").json()
    records = [
        row
        for part in detail["parts"]
        for revision in part["revisions"]
        for row in revision["prints"]
    ]
    assert [(row["grams"], row["plate_grams"]) for row in records] == [(None, "44"), (None, "44")]
    history = client.get(f"/api/v1/printer/models/{model_id}/prints").json()
    assert history["items"][0]["used_g"] == "44"
    print_page = client.get(f"/api/v1/printer/prints/{attempt['id']}").json()
    assert print_page["attempt"]["usage_lines"][0]["grams"] == "44"


def test_saying_what_was_on_the_plate_makes_the_count_known(
    client: TestClient, session_factory: sessionmaker[Session], plates: Others
) -> None:
    model_id, revision = add_model(session_factory)
    attempt = log_print(client, **_plate(plates, model_id))
    reported = confirm(client, attempt).json()

    known = _set_contents(client, reported, revision, 2)

    assert known["contents_known"]
    confirm(client, known, contents=[{"revision_id": str(revision), "good": 2, "failed": 0}])
    copies = _copies(client, model_id)
    assert (copies["good"], copies["prints_with_unknown_contents"]) == (2, 0)
    summary = _summary(client, model_id)
    assert summary is not None and summary["print_count"] == 1


def test_undoing_the_match_takes_the_unknown_print_back(
    client: TestClient, session_factory: sessionmaker[Session], plates: Others
) -> None:
    model_id, _ = add_model(session_factory)
    attempt = confirm(client, log_print(client, **_plate(plates, model_id))).json()

    client.post(f"{ATTEMPTS}/{attempt['id']}/match/undo", json={"version": attempt["version"]})

    copies = _copies(client, model_id)
    assert (copies["good"], copies["prints_with_unknown_contents"]) == (0, 0)


def test_objects_nobody_linked_keep_the_rest_of_the_plate_unknown(
    client: TestClient, session_factory: sessionmaker[Session], plates: Others, black_b: UUID
) -> None:
    model_id, revision = add_model(session_factory)
    plate = _plate(plates, model_id, (revision, 1), unassigned_objects=("Object_7",))
    attempt = log_print(client, **plate)

    counts = [{"revision_id": str(revision), "good": 1, "failed": 0}]
    saved = confirm(client, attempt, contents=counts, lines=[line(black_b, "10")]).json()

    assert (len(saved["contents"]), saved["contents_known"]) == (1, False)
    copies = _copies(client, model_id)
    assert (copies["good"], copies["confirmed_good"]) == (None, 1)
    # One print, also when the library holds a known and an unknown part of it.
    summary = _summary(client, model_id)
    assert summary is not None and summary["print_count"] == 1
    # The linked part did not use all of the plate's grams.
    assert summary["last_print"]["grams"] is None


def test_the_planner_can_tell_unknown_contents_from_none(
    client: TestClient, session_factory: sessionmaker[Session], plates: Others
) -> None:
    model_id, revision = add_model(session_factory)
    unknown_run, known_run = uuid4(), uuid4()
    log_print(client, planned_run_id=str(unknown_run), **_plate(plates, model_id))
    log_print(client, planned_run_id=str(known_run), **_plate(plates, model_id, (revision, 2)))

    with session_factory() as session:
        summaries = {
            item.planned_run_id: item
            for item in printer.attempts_for_runs(session, [unknown_run, known_run])
        }

    assert not summaries[unknown_run].contents_known
    assert summaries[known_run].contents_known


def test_a_running_job_the_app_cannot_place_has_unknown_contents(
    bench: Bench, plates: Others
) -> None:
    bench.see(look(0))

    with bench.factory() as session:
        [running] = printer.active_attempts(session)

    assert (running.contents, running.contents_known) == ((), False)


def test_merging_keeps_what_is_known_about_the_plate(
    client: TestClient, session_factory: sessionmaker[Session], bench: Bench, plates: Others
) -> None:
    _, revision = add_model(session_factory)
    bench.see(look(0))
    observed = client.get(ATTEMPTS).json()["items"][0]
    manual = log_print(
        client,
        name="Bracket",
        printer_id=observed["printer_id"],
        started_at=look(0).observed_at.isoformat(),
        ended_at=look(600).observed_at.isoformat(),
    )
    _set_contents(client, manual, revision, 2)

    merged = client.post(
        f"{ATTEMPTS}/{observed['id']}/merge",
        json={"version": observed["version"], "other_attempt_id": manual["id"]},
    ).json()

    assert (merged["id"], merged["contents_known"]) == (observed["id"], True)
    assert merged["contents"][0]["copies"] == 2


def test_a_print_outside_the_library_has_nothing_unknown_on_it(
    client: TestClient, plates: Others
) -> None:
    attempt = log_print(client, name="Clip for a friend")

    answered = client.put(
        f"{ATTEMPTS}/{attempt['id']}/match",
        json={"version": attempt["version"], "not_in_library": True},
    ).json()

    assert (attempt["contents_known"], answered["contents_known"]) == (False, True)

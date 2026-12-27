"""One plan from the first calculation to its undo, through the routes and the worker, on the
enclosure of the design. After every step each spool holds what the accepted plan says."""

from collections import Counter
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.planner import plan_store
from filamentry.planner.jobs import follow_every_minute
from filamentry.planner.models import RunRow
from filamentry.planner.plan_contracts import PlanState, StoredPlan
from filamentry.printer import service as printer
from filamentry.spools import service as spools
from tests.planner_scene import PlannerScene, grams_of, open_project
from tests.test_planner_accept_support import check_grams
from tests.test_planner_calculate_support import PLANNER, add_fit_checks, calculate

pytestmark = pytest.mark.postgres

ATTEMPTS = "/api/v1/printer/attempts"


def ok(response: Any) -> dict[str, Any]:
    assert response.status_code in (200, 201), response.text
    found: dict[str, Any] = response.json()

    return found


def accepted(session: Session) -> StoredPlan:
    session.expire_all()
    plan = plan_store.accepted_plan(session)
    assert plan is not None

    return plan


def check_held(scene: PlannerScene) -> dict[str, int]:
    """Per spool: the accepted plan, without the prints that were confirmed. Returns it."""
    session = scene.session
    plan = accepted(session)
    run_ids = [run.run_id for run in plan.runs]
    confirmed = {
        one.planned_run_id
        for one in printer.attempts_for_runs(session, run_ids)
        if one.usage_confirmed
    }
    planned: Counter[UUID] = Counter()

    for run in plan.runs:
        for line in run.lines:
            if run.place is not None and run.run_id not in confirmed and line.spool_id is not None:
                planned[line.spool_id] += line.reserved_g or Decimal(0)  # type: ignore[assignment]

    free = spools.free_filament(session, list(scene.spools.values()))

    for name, spool_id in scene.spools.items():
        assert free[spool_id].reserved_g == planned[spool_id], name

    # No reservation belongs to anything else than this plan or a print.
    check_grams(session, scene.spools)

    return {name: int(planned[spool_id]) for name, spool_id in scene.spools.items()}


def propose_and_accept(client: TestClient, factory: sessionmaker[Session]) -> dict[str, Any]:
    answer = calculate(client, factory)
    assert answer["outcome"] == "new_plan", answer
    page = ok(client.get(f"{PLANNER}/proposals/{answer['proposal_id']}"))
    assert page["can_accept"], page["changed"]
    path = f"{PLANNER}/proposals/{answer['proposal_id']}/accept"

    return ok(client.post(path, json={"basis": page["basis"]}))


def undo(client: TestClient, event_id: str) -> Any:
    return client.post(f"{PLANNER}/undo/{event_id}")


def test_from_the_first_calculation_to_undo(
    session: Session,
    client: TestClient,
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scene = open_project(session, monkeypatch)
    add_fit_checks(scene)
    session.commit()

    # --- Calculate and accept ---

    first = propose_and_accept(client, session_factory)
    held = check_held(scene)
    assert sum(held.values()) == 1209
    assert first["reserved_g"] == "1209"

    # --- Undo and put it back, while nothing has started ---

    preview = ok(client.get(f"{PLANNER}/undo/{first['event_id']}"))
    undone = ok(undo(client, first["event_id"]))
    assert preview["detail"] == undone["detail"]
    session.expire_all()
    assert plan_store.accepted_plan(session) is None
    assert {scene.amounts(name)[1] for name in scene.spools} == {0}
    ok(undo(client, undone["event_id"]))
    assert check_held(scene) == held

    # --- Mark the first plate as started ---

    [run] = [one for one in accepted(session).runs if one.place == 1]
    assert run.run_id == scene.runs["01"]
    scene.set_clock("2026-01-15 19:46")
    session.commit()
    facts = ok(client.get(f"{PLANNER}/runs/{run.run_id}/started"))
    assert facts["can_start"], facts
    spool_id = facts["spools"][0]["spool"]["spool_id"]
    started = ok(
        client.post(
            f"{PLANNER}/runs/{run.run_id}/started",
            json={
                "started_at": "2026-01-15T18:45:00Z",
                "spools": [{"channel": 1, "spool_id": spool_id}],
            },
        )
    )
    assert check_held(scene) == held

    # A print of this plan started, so taking it back isn't possible any more.
    refused = undo(client, first["event_id"])
    assert (refused.status_code, refused.json()["code"]) in (
        (409, "cannot_be_undone"),
        (409, "already_undone"),
    )
    assert check_held(scene) == held

    # --- Confirm it ---

    scene.set_clock("2026-01-15 23:30")
    session.commit()
    attempt = ok(client.get(f"{ATTEMPTS}/{started['attempt_id']}"))
    ok(
        client.post(
            f"{ATTEMPTS}/{attempt['id']}/confirm",
            json={
                "version": attempt["version"],
                "result": "good",
                "times": {
                    "started_at": "2026-01-15T18:45:00Z",
                    "ended_at": "2026-01-15T20:49:00Z",
                },
                "lines": [{"spool_id": spool_id, "channel": 1, "grams": str(grams_of("01"))}],
            },
        )
    )
    after_first = check_held(scene)
    assert sum(held.values()) - sum(after_first.values()) == 27

    # --- Follow ---

    follow_every_minute(session_factory)
    follow_every_minute(session_factory)
    assert check_held(scene) == after_first
    page = ok(client.get(f"{PLANNER}/page"))
    assert page["plan"]["plan_id"] == first["plan_id"]

    # --- Another plan, and back to the one before it ---

    left_out = {"kind": "left_out", "run_id": str(scene.runs["06"]), "is_left_out": True}
    ok(client.patch(f"{PLANNER}/draft", json={"changes": [left_out]}))
    second = propose_and_accept(client, session_factory)
    assert second["plan_id"] != first["plan_id"]
    without_06 = check_held(scene)
    assert sum(after_first.values()) - sum(without_06.values()) == 150

    ok(undo(client, second["event_id"]))
    assert str(accepted(session).plan_id) == first["plan_id"]
    assert check_held(scene) == after_first
    [is_left_out] = session.scalars(select(RunRow.is_left_out).where(RunRow.id == scene.runs["06"]))
    assert is_left_out is False

    # --- Stop the project ---

    [item] = ok(client.get(f"{PLANNER}/items"))["items"]
    ok(client.post(f"{PLANNER}/items/{item['project_id']}/stop", json={"version": item["version"]}))
    session.expire_all()
    plan = plan_store.read_plan(session, UUID(first["plan_id"]))
    assert plan is not None
    assert plan.state is PlanState.FINISHED
    assert {scene.amounts(name)[1] for name in scene.spools} == {0}
    check_grams(session, scene.spools)

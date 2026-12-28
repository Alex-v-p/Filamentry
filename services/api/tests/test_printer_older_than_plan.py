"""Prints from before the plan was accepted: they never fill a planned print by themselves."""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.clock import utc_now
from filamentry.demo.data import at
from filamentry.planner import plan_store
from filamentry.planner.accepting import holding
from filamentry.printer import attempts
from filamentry.printer.attempts import NewAttempt
from filamentry.printer.contracts import AttemptState
from filamentry.spools import service as spools
from filamentry.spools.contracts import ReservationState
from tests.filament_scene import follow
from tests.planner_scene import accepted_plan, open_project
from tests.test_demo_plan import OwnThing, own_thing

pytestmark = pytest.mark.postgres

ATTEMPTS = "/api/v1/printer/attempts"
HELD = [ReservationState.HELD]
# Its print is settled, so nothing is held for it any more.
SETTLED = [ReservationState.CONSUMED]


@dataclass(frozen=True)
class Planned:
    """A plan of the owner's own plate, accepted an hour ago, with 25 g reserved on Grey."""

    session: Session
    client: TestClient
    own: OwnThing
    accepted_at: datetime

    def around(self, start_min: int, end_min: int) -> dict[str, Any]:
        """The times of a print, in minutes from when the plan was accepted."""
        return {
            "started_at": (self.accepted_at + timedelta(minutes=start_min)).isoformat(),
            "ended_at": (self.accepted_at + timedelta(minutes=end_min)).isoformat(),
        }

    def body(self, times: Mapping[str, Any], **more: Any) -> dict[str, Any]:
        """What "Log a print" sends for a plate that is chosen there."""
        line = {
            "spool_id": str(self.own.spool_id),
            "channel": 1,
            "grams": "5",
            "provenance": "manual",
        }

        return {
            "plate_id": str(self.own.run.plate_id),
            "result": "good",
            "lines": [line],
            **times,
            **more,
        }

    def post(self, path: str, body: Mapping[str, Any]) -> dict[str, Any]:
        done = self.client.post(path, json=body, headers={"Idempotency-Key": str(uuid4())})
        assert done.status_code in (200, 201), done.text
        found: dict[str, Any] = done.json()

        return found

    def link(self, attempt: Mapping[str, Any], **more: Any) -> dict[str, Any]:
        """What the page of a print sends for a plate that is chosen there."""
        body = {
            "version": attempt["version"],
            "plate_id": str(self.own.run.plate_id),
            "not_used": [],
            **more,
        }
        done = self.client.put(f"{ATTEMPTS}/{attempt['id']}/match", json=body)
        assert done.status_code == 200, done.text
        found: dict[str, Any] = done.json()

        return found

    def reservations(self) -> list[ReservationState]:
        self.session.expire_all()
        run_id = self.run_id

        return [one.state for one in spools.reservations_for_runs(self.session, [run_id])[run_id]]

    @property
    def run_id(self) -> UUID:
        return self.own.run.run_id


@pytest.fixture
def planned(session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch) -> Planned:
    scene = open_project(session, monkeypatch)
    own = own_thing(scene)
    template = scene.new_plan()
    follow(monkeypatch, is_demo=False)
    accepted_at = utc_now() - timedelta(hours=1)
    starts_at = utc_now() + timedelta(hours=1)
    run = replace(
        own.run,
        place=1,
        starts_at=starts_at,
        ends_at=starts_at + timedelta(hours=1),
        off_bed_at=starts_at + timedelta(hours=1),
    )
    plan = replace(template, runs=(run,), is_demo=False)
    plan_store.lock_planner(session)
    plan_id = plan_store.store_proposal(session, plan, accepted_at)
    spools.replace_reservations(
        session, OWNER, release_runs=[], reserve=holding.lines_to_reserve(session, plan.runs)
    )
    plan_store.mark_accepted(session, plan_id, accepted_at)
    session.commit()

    return Planned(session, client, replace(own, run=run), accepted_at)


def test_a_logged_print_from_before_the_plan_leaves_the_plate_planned(planned: Planned) -> None:
    body = planned.body(planned.around(-60, -38))
    effect = planned.post(f"{ATTEMPTS}/preview", body)
    logged = planned.post(ATTEMPTS, body)

    assert (logged["plate_id"], logged["planned_run_id"]) == (str(planned.own.run.plate_id), None)
    assert planned.reservations() == HELD
    # The form said the same before saving.
    [grey] = effect["spools"]
    assert Decimal(grey["released_g"]) == 0
    assert effect["plan"]["still_fits"] is True


@pytest.mark.parametrize(
    "minutes", [(5, 27), (-10, 12)], ids=["after it", "going on when it was accepted"]
)
def test_a_logged_print_that_ended_after_the_plan_fills_the_plate(
    planned: Planned, minutes: tuple[int, int]
) -> None:
    body = planned.body(planned.around(*minutes))
    effect = planned.post(f"{ATTEMPTS}/preview", body)
    logged = planned.post(ATTEMPTS, body)

    assert logged["planned_run_id"] == str(planned.run_id)
    assert planned.reservations() == SETTLED
    assert Decimal(effect["spools"][0]["released_g"]) == 25


def test_a_logged_print_without_times_fills_the_plate(planned: Planned) -> None:
    """Without its grams, because the spool may have been weighed while it printed."""
    body = {"plate_id": str(planned.own.run.plate_id), "status": "finished"}
    logged = planned.post(ATTEMPTS, body)

    assert logged["planned_run_id"] == str(planned.run_id)
    assert planned.reservations() == [ReservationState.AWAITING_SETTLEMENT]


def test_a_print_that_is_named_as_the_planned_one_fills_it_whenever_it_ran(
    planned: Planned,
) -> None:
    """ "Mark as printed" in the planner."""
    times = planned.around(-60, -38)
    logged = planned.post(ATTEMPTS, planned.body(times, planned_run_id=str(planned.run_id)))

    assert logged["planned_run_id"] == str(planned.run_id)
    assert planned.reservations() == SETTLED


@pytest.mark.parametrize(
    ("minutes", "is_planned"), [((-60, -38), False), ((5, 27), True)], ids=["before", "after"]
)
def test_linking_a_print_to_the_plate_asks_the_same(
    planned: Planned, minutes: tuple[int, int], is_planned: bool
) -> None:
    unlinked = planned.body(planned.around(*minutes), plate_id=None, name="Hook")
    linked = planned.link(planned.post(ATTEMPTS, unlinked))

    assert linked["plate_id"] == str(planned.own.run.plate_id)
    assert linked["planned_run_id"] == (str(planned.run_id) if is_planned else None)
    assert planned.reservations() == (SETTLED if is_planned else HELD)

    again = planned.link(linked)

    assert again["planned_run_id"] == linked["planned_run_id"]


@pytest.mark.parametrize(
    ("started", "is_planned"),
    [("2026-01-15 16:00", False), ("2026-01-15 18:15", True)],
    ids=["before", "after"],
)
def test_a_demo_print_is_compared_on_the_clock_of_the_recording(
    session: Session,
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    started: str,
    is_planned: bool,
) -> None:
    """The sample plan was accepted there on Thursday at 18:00."""
    scene = accepted_plan(session, monkeypatch)
    scene.set_clock("2026-01-15 20:00")
    logged = attempts.log(
        session,
        OWNER,
        NewAttempt(
            AttemptState.SUCCEEDED,
            plate_id=scene.plates["01"],
            started_at=at(started),
            ended_at=at(started) + timedelta(hours=1),
        ),
    )

    assert logged.planned_run_id == (scene.runs["01"] if is_planned else None)

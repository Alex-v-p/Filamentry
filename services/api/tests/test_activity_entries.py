"""What one entry keeps, several choices per filter, and entries grouped by request."""

from datetime import timedelta
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity import service
from filamentry.activity.contracts import (
    APP,
    OWNER,
    ActivityEvent,
    ActivityOutcome,
    ActivityTopic,
    Actor,
    ActorType,
    LinkedItem,
)
from filamentry.core.clock import utc_now
from filamentry.core.correlation import correlation
from filamentry.core.database import unit_of_work
from filamentry.core.ids import new_id

pytestmark = pytest.mark.postgres

Factory = sessionmaker[Session]

ACTIVITY = "/api/v1/activity"
PLAN = new_id()
WHITE = new_id()
MODEL = new_id()


def _record(factory: Factory, *events: ActivityEvent) -> list[UUID]:
    """One request: its entries share a correlation ID."""
    with correlation(), unit_of_work(factory) as session:
        return [service.record(session, event) for event in events]


RESERVED = ActivityEvent(
    OWNER,
    "plan.accepted",
    "plan",
    PLAN,
    "Reserved 1,209 g for a plan.",
    facts={"reserved_g": "1209"},
    items=(LinkedItem("spool", WHITE, "White", code="W-02", facts={"reserved_g": "565"}),),
)
TAGGED = ActivityEvent(
    Actor(ActorType.AI, "ai-node"), "tag.added", "model", MODEL, "Added a tag.", target_label="Comb"
)
FAILED = ActivityEvent(
    APP, "alert.raised", "alert", new_id(), "Camera lost.", outcome=ActivityOutcome.FAILED
)
SIGNED_IN = ActivityEvent(OWNER, "auth.signed_in", "account", None, "Signed in.")


def _get(client: TestClient, path: str = "", **filters: Any) -> Any:
    answer = client.get(f"{ACTIVITY}{path}", params=filters)
    assert answer.status_code == 200, answer.text

    return answer.json()


def _actions(client: TestClient, **filters: Any) -> set[str]:
    return {item["action"] for item in _get(client, **filters)["items"]}


def test_an_entry_keeps_its_facts_and_items_as_they_were(
    client: TestClient, session_factory: Factory
) -> None:
    began = utc_now() - timedelta(seconds=50)
    lost = ActivityEvent(
        APP,
        "camera.lost",
        "alert",
        PLAN,
        "Camera picture lost.",
        outcome=ActivityOutcome.SEEN,
        occurred_at=began,
        sample=True,
    )
    [reserved] = _record(session_factory, RESERVED)
    [noticed] = _record(session_factory, lost)

    entry = _get(client, f"/{reserved}")["event"]

    assert entry["facts"] == {"reserved_g": "1209"}
    kept = ("kind", "id", "name", "code", "facts")
    assert [{key: item[key] for key in kept} for item in entry["items"]] == [
        {"kind": "plan", "id": str(PLAN), "name": None, "code": None, "facts": {}},
        {
            "kind": "spool",
            "id": str(WHITE),
            "name": "White",
            "code": "W-02",
            "facts": {"reserved_g": "565"},
        },
    ]
    assert (entry["sample"], entry["result"], entry["topic"]) == (False, "succeeded", "plans")

    late = _get(client, f"/{noticed}")["event"]

    assert (late["sample"], late["result"]) == (True, "seen")
    assert late["occurred_at"] < late["recorded_at"]


@pytest.mark.parametrize(
    ("filters", "expected"),
    [
        ({"actor_type": ["ai", "app"]}, {"tag.added", "alert.raised"}),
        ({"actor_type": ["ai", "app"], "result": ["failed", "cancelled"]}, {"alert.raised"}),
        ({"topic": ["models", "plans"]}, {"tag.added", "plan.accepted"}),
        # Every kind belongs somewhere: what no other topic claims is found under settings.
        ({"topic": "settings"}, {"auth.signed_in"}),
        ({"topic": ["settings", "alerts"]}, {"auth.signed_in", "alert.raised"}),
        ({"action": ["tag.added", "auth.signed_in"]}, {"tag.added", "auth.signed_in"}),
        # Any linked item counts, not only the target.
        ({"item_id": str(WHITE)}, {"plan.accepted"}),
        ({"item_id": [str(WHITE), str(MODEL)]}, {"plan.accepted", "tag.added"}),
        ({"q": "w-02"}, {"plan.accepted"}),
        ({"q": "white"}, {"plan.accepted"}),
        # The name of a stored field is not a word in the history.
        ({"q": "kind"}, set()),
    ],
)
def test_choices_in_one_filter_widen_and_filters_narrow(
    client: TestClient, session_factory: Factory, filters: dict[str, Any], expected: set[str]
) -> None:
    _record(session_factory, RESERVED, TAGGED, FAILED, SIGNED_IN)

    assert _actions(client, **filters) == expected


@pytest.mark.parametrize(
    ("action", "target_type", "topic"),
    [
        ("models.tagged", "library", "models"),
        ("model.added", "model", "models"),
        ("part.added", "part", "models"),
        ("revision.added", "revision", "models"),
        ("import.confirmed", "import", "models"),
        ("plate.added", "plate", "models"),
        ("ai.proposal_accepted", "ai_proposal", "models"),
        ("ai.run_cancelled", "ai_run", "models"),
        ("spool.weighed", "spool", "filament"),
        # The action says more than the target here.
        ("slot.assigned", "printer", "filament"),
        ("reservation.created", "spool", "plans"),
        ("detection.finding_raised", "attempt", "alerts"),
        ("detection.trial_created", "ai_trial", "alerts"),
        ("reservation.restored", "planned_run", "plans"),
        ("attempt.settled", "attempt", "prints"),
        ("printer.monitoring_paused", "printer", "settings"),
        ("spool_settings.updated", "spool_settings", "settings"),
        ("folder.trusted", "watched_folder", "settings"),
        ("ai.controls_changed", "ai_controls", "settings"),
        ("auth.signed_in", "account", "settings"),
    ],
)
def test_every_kind_in_use_is_shown_and_found_under_its_topic(
    client: TestClient, session_factory: Factory, action: str, target_type: str, topic: str
) -> None:
    _record(session_factory, ActivityEvent(OWNER, action, target_type, None, "Synthetic."))

    found = {
        choice: [entry["topic"] for entry in _get(client, topic=choice)["items"]]
        for choice in ActivityTopic
    }

    assert found == {choice: [topic] if choice == topic else [] for choice in ActivityTopic}


def test_print_settlements_are_found_under_prints_and_filament(
    client: TestClient, session_factory: Factory
) -> None:
    actions = (
        "ledger.consumed",
        "ledger.consumed_together",
        "ledger.corrected",
        "ledger.undone",
        "ledger.put_back",
    )
    _record(
        session_factory,
        *(ActivityEvent(OWNER, action, "attempt", None, "Synthetic.") for action in actions),
        ActivityEvent(OWNER, "attempt.started", "attempt", None, "Synthetic."),
    )

    assert {row["action"] for row in _get(client, topic="filament")["items"]} == set(actions)
    assert {row["action"] for row in _get(client, topic="prints")["items"]} == {
        *actions,
        "attempt.started",
    }


def test_logging_and_removing_a_print_are_found_under_filament_when_a_spool_is_linked(
    client: TestClient, session_factory: Factory
) -> None:
    spool = LinkedItem("spool", WHITE, "Black D", "B-04")
    _record(
        session_factory,
        ActivityEvent(
            OWNER,
            "attempt.logged",
            "attempt",
            new_id(),
            "Logged a print of Clip",
            items=(spool,),
        ),
        ActivityEvent(
            OWNER,
            "attempt.removed",
            "attempt",
            new_id(),
            "Removed the print of Clip",
            detail="5 g went back on Black D.",
            items=(spool,),
        ),
        ActivityEvent(OWNER, "attempt.logged", "attempt", new_id(), "Logged without a spool."),
    )

    found = _get(client, topic="filament")["items"]

    assert {row["action"] for row in found} == {"attempt.logged", "attempt.removed"}
    assert len(found) == 2
    removed = next(row for row in found if row["action"] == "attempt.removed")
    assert removed["detail"] == [{"type": "text", "text": "5 g went back on Black D."}]


def test_one_request_is_one_group_with_its_steps_in_order(
    client: TestClient, session_factory: Factory
) -> None:
    task = _record(session_factory, RESERVED, TAGGED)
    [alone] = _record(session_factory, SIGNED_IN)

    page = _get(client, "/groups")

    assert page["total"] == 2
    assert [[step["id"] for step in group["steps"]] for group in page["items"]] == [
        [str(alone)],
        [str(entry) for entry in task],
    ]
    assert page["items"][1]["occurred_at"] == page["items"][1]["steps"][-1]["occurred_at"]


def test_a_match_in_one_step_shows_the_whole_group(
    client: TestClient, session_factory: Factory
) -> None:
    _record(session_factory, RESERVED, TAGGED)
    _record(session_factory, SIGNED_IN)

    page = _get(client, "/groups", actor_type="ai")

    assert page["total"] == 1
    assert [step["action"] for step in page["items"][0]["steps"]] == ["plan.accepted", "tag.added"]


def test_groups_come_in_pages(client: TestClient, session_factory: Factory) -> None:
    for _ in range(3):
        _record(session_factory, RESERVED, TAGGED)

    pages = [_get(client, "/groups", limit=2, offset=offset) for offset in (0, 2, 4)]

    assert [len(page["items"]) for page in pages] == [2, 1, 0]
    assert {page["total"] for page in pages} == {3}
    assert len({group["correlation_id"] for page in pages for group in page["items"]}) == 3


def test_a_long_group_says_how_many_steps_it_has(
    client: TestClient, session_factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(service, "GROUP_STEPS_LIMIT", 1)
    _record(session_factory, RESERVED, TAGGED)

    [group] = _get(client, "/groups")["items"]

    assert ([step["action"] for step in group["steps"]], group["step_count"]) == (
        ["plan.accepted"],
        2,
    )


def test_an_entry_recorded_outside_a_request_is_its_own_group(
    client: TestClient, session_factory: Factory
) -> None:
    for _ in range(2):
        with unit_of_work(session_factory) as session:
            service.record(session, SIGNED_IN)

    assert _get(client, "/groups")["total"] == 2

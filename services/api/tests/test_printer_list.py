"""All prints and one print: filters, counts, order and what was known (D6, "One print and all
prints"; criterion 56)."""

from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import event, insert
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.database import get_engine
from filamentry.printer.contracts import AttemptOrigin, AttemptState, OwnerResult
from filamentry.printer.models import Attempt
from filamentry.spools import service as spools
from filamentry.spools.contracts import AmountState, SpoolStock
from tests.test_printer_results_support import Workshop, demo_workshop, workshop

pytestmark = pytest.mark.postgres
__all__ = ["demo_workshop", "workshop"]

PRINTS = "/api/v1/printer/prints"


def _list(workshop: Workshop, **query: Any) -> dict[str, Any]:
    response = workshop.client.get(PRINTS, params=query)
    assert response.status_code == 200, response.text
    found: dict[str, Any] = response.json()

    return found


def _names(workshop: Workshop, **query: Any) -> list[str]:
    return [row["name"] for row in _list(workshop, **query)["items"]]


def _open(workshop: Workshop, attempt_id: UUID | str) -> dict[str, Any]:
    response = workshop.client.get(f"{PRINTS}/{attempt_id}")
    assert response.status_code == 200, response.text
    found: dict[str, Any] = response.json()

    return found


def _pay(workshop: Workshop, spool: str, price: str) -> None:
    """For a spool of 1 kg."""
    with workshop.factory.begin() as session:
        spool_id = workshop.spools[spool]
        details = spools.get_spool(session, spool_id)
        bought = replace(details.description, price=Decimal(price), bought_net_g=Decimal(1000))
        spools.update_spool(session, OWNER, spool_id, bought, version_read=details.version)


@pytest.fixture
def prints(workshop: Workshop) -> dict[str, str]:
    """One of every kind, with their addresses."""
    workshop.model("Shelf label", "Label", "Bracket")
    plate = workshop.plate("Shelf label", "01", "8", "Label", "Bracket")
    grams = [workshop.line("Black A", "8")]
    label, bracket = workshop.revisions["Label"], workshop.revisions["Bracket"]
    partly = workshop.log(
        "partly_good",
        plate_id=str(plate),
        started_at="09:00",
        ended_at="10:00",
        lines=grams,
        contents=[
            {"revision_id": str(label), "good": 1, "failed": 0},
            {"revision_id": str(bracket), "good": 0, "failed": 1},
        ],
    )
    good = workshop.log(name="Desk hook", started_at="10:30", ended_at="13:30", lines=grams)
    failed = workshop.log(
        "failed",
        name="Cable clip",
        started_at="14:00",
        ended_at="14:10",
        notes="Came loose from the bed",
        lines=[workshop.line("Black A", "2"), workshop.line("White", None, channel=2)],
    )
    waiting = workshop.observed("Two-tone label", started="15:00")
    workshop.end(waiting, "15:40", AttemptState.FAILED)
    still = workshop.client.post(
        "/api/v1/printer/attempts",
        json={"status": "started", "name": "Still going"},
        headers={"Idempotency-Key": str(uuid4())},
    ).json()

    return {
        "partly": partly["id"],
        "good": good["id"],
        "failed": failed["id"],
        "waiting": str(waiting),
        "still": still["id"],
    }


# --- The list -------------------------------------------------------------------------------------


def test_the_totals_are_the_same_whatever_is_chosen(
    workshop: Workshop, prints: dict[str, str]
) -> None:
    totals = _list(workshop)["totals"]

    assert totals == {
        # Partly good counts as good; a print that isn't confirmed only counts as "needs you".
        "results": {"good": 2, "failed": 1, "cancelled": 0, "unknown": 0},
        "needs_you": 2,
        "without_model": 3,
        "by_hand": 3,
        # Also the one that is still printing, which isn't in this list.
        "to_confirm": 3,
    }
    assert _list(workshop, result="failed", text="nothing")["totals"] == totals


@pytest.mark.parametrize(
    ("query", "names"),
    [
        ({}, ["Two-tone label", "Cable clip", "Desk hook", "Plate 01"]),
        ({"result": "good"}, ["Desk hook", "Plate 01"]),
        ({"result": ["good", "failed"]}, ["Cable clip", "Desk hook", "Plate 01"]),
        ({"needs_you": True}, ["Two-tone label", "Cable clip"]),
        ({"needs_you": True, "result": "failed"}, ["Cable clip"]),
        ({"without_model": True, "by_hand": True}, ["Cable clip", "Desk hook"]),
        ({"text": "LOOSE from"}, ["Cable clip"]),
        ({"text": "bracket"}, ["Plate 01"]),
        ({"text": "shelf"}, ["Plate 01"]),
        ({"text": "100%"}, []),
        ({"order": "oldest"}, ["Plate 01", "Desk hook", "Cable clip", "Two-tone label"]),
        ({"order": "longest"}, ["Desk hook", "Plate 01", "Two-tone label", "Cable clip"]),
        ({"order": "most_filament"}, ["Desk hook", "Plate 01", "Cable clip", "Two-tone label"]),
        ({"limit": 1, "offset": 1}, ["Cable clip"]),
    ],
)
def test_filters_and_orders(
    workshop: Workshop, prints: dict[str, str], query: dict[str, Any], names: list[str]
) -> None:
    found = [
        "Plate 01" if row["attempt_id"] == prints["partly"] else row["name"]
        for row in _list(workshop, **query)["items"]
    ]

    assert found == names


def test_a_row_says_what_is_known_and_never_guesses(
    workshop: Workshop, prints: dict[str, str]
) -> None:
    rows = {row["attempt_id"]: row for row in _list(workshop)["items"]}
    partly = rows[prints["partly"]]
    assert (partly["model_name"], sorted(partly["part_names"])) == (
        "Shelf label",
        ["Bracket", "Label"],
    )
    assert (partly["good"], partly["copies"], partly["used_g"]) == (1, 2, "8")
    assert [one["label"] for one in partly["spools"]] == ["Black A"]

    # White is still open.
    failed = rows[prints["failed"]]
    assert (failed["used_g"], failed["used_is_minimum"], failed["needs_you"]) == ("2", True, True)

    waiting = rows[prints["waiting"]]
    assert (waiting["result"], waiting["reported"]) == (None, "failed")
    assert (waiting["used_g"], waiting["good"], waiting["copies"]) == (None, None, None)


def test_a_day_is_that_of_the_end_in_the_time_zone_of_the_app(workshop: Workshop) -> None:
    with workshop.factory.begin() as session:
        for name, ended_at in (
            # 00:30 on Friday in Brussels.
            ("After midnight", datetime(2026, 1, 15, 23, 30, tzinfo=UTC)),
            ("Before midnight", datetime(2026, 1, 15, 22, 30, tzinfo=UTC)),
        ):
            session.add(
                Attempt(
                    origin=AttemptOrigin.IMPORTED,
                    state=AttemptState.SUCCEEDED,
                    label=name,
                    started_at=datetime(2026, 1, 15, 21, tzinfo=UTC),
                    ended_after=ended_at,
                    ended_by=ended_at,
                )
            )

    assert _names(workshop, first_day="2026-01-16", last_day="2026-01-16") == ["After midnight"]
    assert _names(workshop, last_day="2026-01-15") == ["Before midnight"]
    assert len(_names(workshop, first_day="2026-01-15", last_day="9999-12-31")) == 2


def test_a_print_without_an_end_stands_at_its_start(workshop: Workshop) -> None:
    workshop.log(name="No end", started_at="12:00")
    workshop.log(name="Earlier", started_at="11:00", ended_at="11:30")
    workshop.log(name="Later", started_at="13:00", ended_at="13:30")

    assert _names(workshop) == ["Later", "No end", "Earlier"]


def test_one_page_is_as_many_questions_with_two_thousand_prints(workshop: Workshop) -> None:
    def add(count: int) -> None:
        moment = datetime(2025, 1, 1, tzinfo=UTC)
        line = {
            "spool_id": str(workshop.spools["Black A"]),
            "channel": 1,
            "grams": "2.5",
            "provenance": "manual",
            "after_weigh_in_g": None,
        }

        with workshop.factory.begin() as session:
            session.execute(
                insert(Attempt),
                [
                    {
                        "origin": AttemptOrigin.MANUAL,
                        "state": AttemptState.SUCCEEDED,
                        "owner_result": OwnerResult.GOOD,
                        "label": f"Print {number}",
                        "started_at": moment + timedelta(hours=number),
                        "ended_after": moment + timedelta(hours=number + 1),
                        "ended_by": moment + timedelta(hours=number + 1),
                        "usage_confirmed": True,
                        "settlement_complete": True,
                        "usage_lines": [line],
                    }
                    for number in range(count)
                ],
            )

    def questions() -> int:
        asked: list[str] = []

        def note(*arguments: Any) -> None:
            asked.append(arguments[2])

        event.listen(get_engine(), "before_cursor_execute", note)

        try:
            found = _list(workshop, text="print", order="most_filament")
        finally:
            event.remove(get_engine(), "before_cursor_execute", note)

        assert len(found["items"]) == 24

        return len(asked)

    add(30)
    few = questions()
    add(2000)

    assert questions() == few


# --- One print ------------------------------------------------------------------------------------


def test_running_recording_shows_current_slots_of_its_printer(demo_workshop: Workshop) -> None:
    printed = demo_workshop.observed("Example clip", started="19:00")
    own = demo_workshop.log(None, status="started", name="Own clip")
    demo_workshop.reached("19:10")
    demo_workshop.swap(1, "Black C", "19:05")

    shown = _open(demo_workshop, printed)

    assert shown["slots_at_start"][0]["spool"]["spool_id"] == str(demo_workshop.spools["Black C"])
    owner_slots = _open(demo_workshop, own["id"])["slots_at_start"]
    assert [slot["content"] for slot in owner_slots] == ["unknown"] * 4


def test_running_print_does_not_send_an_upper_bound_as_slot_grams(
    demo_workshop: Workshop, monkeypatch: pytest.MonkeyPatch
) -> None:
    printed = demo_workshop.observed("Example clip", started="19:00")
    demo_workshop.reached("19:10")
    stock = spools.list_stock
    spool_id = demo_workshop.spools["Black A"]

    def list_stock(
        session: Session,
        spool_ids: Sequence[UUID] | None = None,
        *,
        demo_now: datetime | None = None,
    ) -> list[SpoolStock]:
        return [
            replace(one, amount_state=AmountState.AT_MOST, net_g=Decimal("176"))
            if one.spool_id == spool_id
            else one
            for one in stock(session, spool_ids, demo_now=demo_now)
        ]

    monkeypatch.setattr(spools, "list_stock", list_stock)
    slot = _open(demo_workshop, printed)["slots_at_start"][0]

    assert slot["spool"]["spool_id"] == str(spool_id)
    assert slot["net_g"] is None


def test_one_print_says_what_was_in_the_slots_and_what_it_costs(workshop: Workshop) -> None:
    workshop.model("Clip")
    plate = workshop.plate("Clip", "01", "21.54")
    _pay(workshop, "Black A", "20")
    printed = workshop.observed("Clip", started="19:45", plate_id=plate)
    workshop.end(printed, "21:54")

    waiting = _open(workshop, printed)
    assert [(slot["channel"], slot["content"]) for slot in waiting["slots_at_start"]] == [
        (1, "spool"),
        (2, "spool"),
        (3, "empty"),
        # The owner's four slots are always there; nobody filled this one in.
        (4, "unknown"),
    ]
    assert waiting["slots_at_start"][0]["spool"]["label"] == "Black A"
    assert waiting["slots_at_start"][0]["net_g"] == "183"
    # About, from the estimate: nothing came off yet.
    assert (waiting["cost"], waiting["cost_is_estimate"]) == ("0.43", True)
    assert waiting["cost_exact"] == "0.4308"
    assert waiting["picture"] == "model"

    lines = [workshop.line("Black A", "10"), workshop.line("White", "5", channel=2)]
    workshop.confirm(printed, lines=lines)
    confirmed = _open(workshop, printed)
    assert (confirmed["cost"], confirmed["cost_is_estimate"]) == ("0.20", False)
    # White has no price.
    assert confirmed["cost_is_minimum"]


def test_an_end_nobody_saw_gives_a_range_and_at_least_a_length(workshop: Workshop) -> None:
    printed = workshop.observed("Two-tone label", started="18:01")

    with workshop.factory.begin() as session:
        attempt = session.get_one(Attempt, printed)
        attempt.state = AttemptState.FAILED
        attempt.ended_after = attempt.started_at and attempt.started_at + timedelta(minutes=30)
        attempt.ended_by = attempt.started_at and attempt.started_at + timedelta(minutes=35)

    found = _open(workshop, printed)

    assert (found["duration_s"], found["duration_is_minimum"]) == (1800, True)
    assert not found["end"]["is_seen"]


def test_a_merged_print_leads_to_the_one_that_stays(workshop: Workshop) -> None:
    printed = workshop.observed("Clip", started="19:00")
    workshop.end(printed, "19:30")
    logged = workshop.log(name="Clip", started_at="19:00", ended_at="19:35")
    workshop.merge(printed, logged["id"])

    assert _open(workshop, logged["id"])["attempt"]["id"] == str(printed)
    assert len(_list(workshop)["items"]) == 1


def test_a_removed_print_can_still_be_opened_but_is_in_no_list(workshop: Workshop) -> None:
    logged = workshop.log(name="Desk hook", started_at="19:00", ended_at="19:35")
    assert workshop.send(logged["id"], "remove").status_code == 200

    assert _open(workshop, logged["id"])["attempt"]["removed_at"] is not None
    assert _list(workshop)["items"] == []

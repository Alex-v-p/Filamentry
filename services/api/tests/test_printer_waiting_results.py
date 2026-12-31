"""When a saved result that isn't counted is booked, and when only the owner can do that (D6, I366,
I367 and I400)."""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest

from filamentry.activity.contracts import OWNER
from filamentry.core.database import unit_of_work
from filamentry.printer import print_acts
from filamentry.printer.saved_form import Confirmation, PrintTimes
from tests.filament_scene import at
from tests.test_library_parts import wait_until_blocked
from tests.test_printer_results_support import ATTEMPTS, Workshop, key, workshop

pytestmark = pytest.mark.postgres
__all__ = ["workshop"]

AFTER_PLATE_01 = Decimal("161.46")


def move(workshop: Workshop, attempt_id: str, started: str, ended: str) -> dict[str, Any]:
    times = {"started_at": at(started).isoformat(), "ended_at": at(ended).isoformat()}
    moved: dict[str, Any] = workshop.send(attempt_id, "confirm", times=times).json()

    return moved


def plate_01_printed(workshop: Workshop) -> UUID:
    """Observed and counted: Black A has 161.46 g."""
    observed = workshop.observed("Plate 01", started="19:45", ended="21:54")
    workshop.confirm(observed, lines=[workshop.line("Black A", "21.54")])

    return observed


def log_tests(workshop: Workshop, started: str, ended: str, **line: Any) -> str:
    logged = workshop.log(
        name="Tests",
        started_at=started,
        ended_at=ended,
        lines=[workshop.line("Black A", "21.54", **line)],
    )

    return str(logged["id"])


# --- Two devices ----------------------------------------------------------------------------------


def test_times_that_change_while_the_other_print_is_confirmed(workshop: Workshop) -> None:
    """Both were booked: the second device had read the old times before it waited."""
    observed = workshop.observed("Test clip", started="19:00", ended="19:30")
    logged = workshop.log(
        name="Test clip",
        started_at="20:00",
        ended_at="20:30",
        lines=[workshop.line("Black A", "4")],
    )
    times = Confirmation(times=PrintTimes(at("19:00"), at("19:35")))
    form = {
        "version": workshop.get(observed)["version"],
        "result": "good",
        "lines": [workshop.line("Black A", "4")],
    }

    with ThreadPoolExecutor(max_workers=1) as pool:
        with unit_of_work(workshop.factory) as session:
            print_acts.save_result(
                session, OWNER, UUID(logged["id"]), logged["version"], times, str(uuid4())
            )
            pending = pool.submit(
                workshop.client.post, f"{ATTEMPTS}/{observed}/confirm", json=form, headers=key()
            )
            wait_until_blocked(workshop.factory)

        answer = pending.result(timeout=20)

    assert (answer.status_code, answer.json()["code"]) == (409, "same_print_open")
    assert workshop.net("Black A") == 179


# --- Something came up since it was saved ---------------------------------------------------------


def swapped(workshop: Workshop) -> tuple[str, str]:
    """Criterion 58: Black C was put in the slot during the print. With its start."""
    observed = plate_01_printed(workshop)
    logged = log_tests(workshop, "21:30", "22:30")
    workshop.swap(1, "Black C", "22:10")
    workshop.send(logged, "not-the-same", other_attempt_id=str(observed))

    return logged, "21:30"


@pytest.mark.parametrize("ambiguous", [False, True])
def test_pre_upgrade_waiting_print_matches_its_weighing(
    workshop: Workshop, ambiguous: bool
) -> None:
    from filamentry.printer.models import Attempt

    reading = workshop.weigh("Black A", 183, "20:30")
    observed = workshop.observed("Plate 01", started="21:00", ended="21:54")
    workshop.confirm(observed, lines=[workshop.line("Black A", "4")])
    logged = log_tests(workshop, "20:00", "22:30", after_weigh_in_g="6")
    assert workshop.get(logged)["waiting_because"] == "same_print"
    spool = str(workshop.spools["Black A"])
    with workshop.factory.begin() as session:
        attempt = session.get_one(Attempt, UUID(logged))
        assert attempt.waiting_result
        # The complete JSON shape stored by 0c8fa100. The line had neither
        # allocation nor weighing IDs and seen.weighed used the real clock.
        attempt.waiting_result = {
            "result": "good",
            "contents": [],
            "lines": [
                {
                    "spool_id": spool,
                    "channel": 1,
                    "grams": "21.54",
                    "provenance": "manual",
                    "after_weigh_in_g": "6",
                    "part_after_unknown": False,
                    "waste_missing": False,
                    "estimate_g": None,
                    "estimate_was_current": None,
                }
            ],
            "saved_at": attempt.waiting_result["saved_at"],
            "before_the_end": False,
            "seen": {
                "spools": attempt.waiting_result["seen"]["spools"],
                "weighed": {spool: at("20:30").isoformat()},
            },
            "needs_owner": False,
        }
    if ambiguous:
        workshop.undo_weighing(reading)
        workshop.weigh("Black A", 183, "20:30")
    assert workshop.net("Black A") == 179
    decision = workshop.send(logged, "not-the-same", other_attempt_id=str(observed))
    assert decision.is_success, decision.text
    saved = workshop.get(logged)
    if ambiguous:
        assert saved["waiting_because"] == "changed"
        assert not saved["usage_confirmed"]
        assert workshop.net("Black A") == 179
    else:
        assert saved["waiting_because"] is None
        assert saved["usage_confirmed"]
        assert workshop.net("Black A") == 173


def weighing_undone(workshop: Workshop) -> tuple[str, str]:
    """The saved 6 g after the weighing means nothing without it."""
    weighing = workshop.weigh("Black A", 183, "20:30")
    observed = workshop.observed("Plate 01", started="21:00", ended="21:54")
    workshop.confirm(observed, lines=[workshop.line("Black A", "4")])
    logged = log_tests(workshop, "20:00", "22:30", after_weigh_in_g="6")
    workshop.undo_weighing(weighing)
    workshop.send(logged, "not-the-same", other_attempt_id=str(observed))

    return logged, "20:00"


@pytest.mark.parametrize("prepare", [swapped, weighing_undone])
def test_other_times_never_book_what_waits_for_the_owner(
    workshop: Workshop, prepare: Callable[[Workshop], tuple[str, str]]
) -> None:
    logged, started = prepare(workshop)
    left = workshop.net("Black A")
    assert workshop.get(logged)["waiting_because"] == "changed"

    moved = move(workshop, logged, started, "22:31")

    assert workshop.net("Black A") == left
    assert (moved["waiting_because"], moved["owner_result"]) == ("changed", None)
    assert workshop.form(logged)["proposal"]["lines"][0]["grams"] == "21.54"

    workshop.confirm(logged, lines=[workshop.line("Black A", "10")])
    assert workshop.net("Black A") == Decimal(str(left)) - 10


def test_a_swap_is_still_news_after_other_times_and_the_answer(workshop: Workshop) -> None:
    """The new times are no answer about Black C."""
    observed = plate_01_printed(workshop)
    logged = log_tests(workshop, "21:30", "22:30")
    workshop.swap(1, "Black C", "22:10")
    assert move(workshop, logged, "21:30", "22:31")["waiting_because"] == "same_print"

    workshop.send(logged, "not-the-same", other_attempt_id=str(observed))

    assert workshop.net("Black A") == AFTER_PLATE_01
    assert workshop.get(logged)["waiting_because"] == "changed"


def test_putting_back_is_no_answer_about_a_swap(workshop: Workshop) -> None:
    observed = plate_01_printed(workshop)
    logged = log_tests(workshop, "21:30", "22:30")
    workshop.swap(1, "Black C", "22:10")
    workshop.send(logged, "remove")
    workshop.send(logged, "put-back")

    workshop.send(logged, "not-the-same", other_attempt_id=str(observed))

    assert workshop.net("Black A") == AFTER_PLATE_01
    assert workshop.get(logged)["waiting_because"] == "changed"


def remove_and_put_back(workshop: Workshop, logged: dict[str, Any]) -> None:
    workshop.send(logged["id"], "remove")
    workshop.send(logged["id"], "put-back")


def undo_the_removal(workshop: Workshop, logged: dict[str, Any]) -> None:
    removed = workshop.send(logged["id"], "remove").json()
    assert workshop.undo(removed["undo_id"]).status_code == 200


def undo_logging_and_put_back(workshop: Workshop, logged: dict[str, Any]) -> None:
    assert workshop.undo(logged["undo_id"]).status_code == 200
    workshop.send(logged["id"], "put-back")


@pytest.mark.parametrize(
    "away_and_back", [remove_and_put_back, undo_the_removal, undo_logging_and_put_back]
)
def test_a_print_that_was_away_is_booked_when_nothing_came_up(
    workshop: Workshop, away_and_back: Callable[[Workshop, dict[str, Any]], None]
) -> None:
    observed = workshop.observed("Test clip", started="19:00", ended="19:30")
    workshop.confirm(observed, lines=[workshop.line("Black A", "4")])
    logged = workshop.log(
        name="Hook",
        started_at="19:20",
        ended_at="19:50",
        lines=[workshop.line("Black A", "5")],
    )

    away_and_back(workshop, logged)

    assert workshop.net("Black A") == 179
    assert workshop.get(logged["id"])["waiting_because"] == "same_print"

    workshop.send(logged["id"], "not-the-same", other_attempt_id=str(observed))

    assert workshop.net("Black A") == 174
    booked = workshop.get(logged["id"])
    assert (booked["waiting_because"], booked["owner_result"]) == (None, "good")


def test_a_weighing_that_counts_only_later_stops_the_booking(workshop: Workshop) -> None:
    observed = plate_01_printed(workshop)
    logged = log_tests(workshop, "21:30", "22:30")
    workshop.weigh("Black A", 150, "22:10")

    workshop.send(logged, "not-the-same", other_attempt_id=str(observed))

    assert workshop.net("Black A") == 150
    assert workshop.to_confirm() == {logged: "weighed_in_between"}
    form = workshop.form(logged)
    assert (form["proposal"]["result"], form["lines"][0]["question"]["net_g"]) == ("good", "150")


# --- Another question is still open ---------------------------------------------------------------


def test_other_times_book_nothing_while_a_question_is_open(workshop: Workshop) -> None:
    counted = plate_01_printed(workshop)
    not_confirmed = workshop.observed("Label", started="22:00", ended="22:40")
    logged = log_tests(workshop, "21:30", "22:30")
    assert set(workshop.get(logged)["merge_candidates"]) == {str(counted), str(not_confirmed)}

    moved = move(workshop, logged, "22:00", "22:30")

    assert workshop.net("Black A") == AFTER_PLATE_01
    assert moved["merge_candidates"] == [str(not_confirmed)]
    assert moved["waiting_because"] == "same_print"

    workshop.send(logged, "not-the-same", other_attempt_id=str(not_confirmed))
    assert workshop.net("Black A") == Decimal("139.92")


def test_a_merge_that_ends_the_last_question_books_the_print_that_waited(
    workshop: Workshop,
) -> None:
    first = workshop.observed("Test clip", started="19:00", ended="19:30")
    workshop.confirm(first, lines=[workshop.line("Black A", "4")])
    second = workshop.observed(
        "Test clip again", started="19:31", ended="20:10", possibly_the_same=True
    )
    logged = workshop.log(
        name="Hook",
        started_at="19:20",
        ended_at="19:50",
        lines=[workshop.line("Black A", "5")],
    )
    workshop.send(logged["id"], "not-the-same", other_attempt_id=str(first))
    assert workshop.get(logged["id"])["merge_candidates"] == [str(second)]
    assert workshop.net("Black A") == 179

    merged = workshop.merge(second, first)

    # The 4 g of the merged print went back, and the 5 g of the other one came off.
    assert workshop.net("Black A") == 178
    assert workshop.get(logged["id"])["owner_result"] == "good"
    assert workshop.to_confirm() == {str(first): "merged"}

    assert workshop.undo(merged["undo_id"]).status_code == 200
    assert workshop.net("Black A") == 179
    again = workshop.get(logged["id"])
    assert (again["waiting_because"], again["merge_candidates"]) == ("same_print", [str(second)])


# --- A result without the grams -------------------------------------------------------------------


def test_a_merged_print_keeps_its_grams_when_only_the_result_is_sent(workshop: Workshop) -> None:
    observed = workshop.observed("Test clip", started="19:00", ended="19:30")
    logged = workshop.log(
        name="Clip",
        started_at="19:00",
        ended_at="19:35",
        lines=[workshop.line("Black A", "4")],
    )
    workshop.merge(observed, logged["id"])

    saved = workshop.confirm(observed, "failed")

    assert (saved["waiting_because"], workshop.net("Black A")) == ("merged", 183)
    proposal = workshop.form(observed)["proposal"]
    assert (proposal["result"], proposal["lines"][0]["grams"]) == ("failed", "4")
    assert workshop.to_confirm() == {str(observed): "merged"}

    workshop.confirm(observed, "failed", lines=[workshop.line("Black A", "4")])
    assert workshop.net("Black A") == 179

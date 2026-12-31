"""Two records of one print (D6, "Merging two records", "Every merge, in one table").

Black A has 183 g with 174 g reserved. 4 g is logged by hand, or confirmed first (179 g). Every
request is sent twice (``Workshop._twice``).
"""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import select

from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.printer.contracts import AttemptState, PrinterStatus
from filamentry.printer.models import Attempt, AttemptJob, Printer
from tests.filament_scene import at, signal
from tests.test_library_parts import wait_until_blocked
from tests.test_printer_results_support import ATTEMPTS, Workshop, key, workshop

pytestmark = pytest.mark.postgres
__all__ = ["workshop"]

ALL_RESERVED = 174


def log_clip(workshop: Workshop, grams: str | None = "4", **body: Any) -> str:
    logged = workshop.log(
        **{
            "name": "Test clip",
            "started_at": "19:00",
            "ended_at": "19:35",
            "lines": [workshop.line("Black A", grams)],
            **body,
        }
    )

    return str(logged["id"])


def assert_waits_again(workshop: Workshop, merged_id: str) -> None:
    """Everything went back, the spool is held, and only the form can confirm it."""
    assert workshop.net("Black A") == 183
    assert workshop.free("Black A").new_plates_g == 0
    assert workshop.reserved("Black A") == ALL_RESERVED
    merged = workshop.get(merged_id)
    assert (merged["owner_result"], merged["usage_confirmed"]) == (None, False)


# --- The nine rows of the table -------------------------------------------------------------------


@pytest.mark.parametrize("contact", [True, False])
def test_merge_1_and_4_still_printing_without_a_result(workshop: Workshop, contact: bool) -> None:
    observed = workshop.observed("Test clip", started="19:00", seen="19:20")
    say_that_it_prints(workshop, contact=contact)
    logged = workshop.client.post(
        ATTEMPTS,
        json={"status": "started", "name": "Test clip", "started_at": at("19:01").isoformat()},
    ).json()

    merged = workshop.merge(observed, logged["id"])

    assert_waits_again(workshop, merged["id"])
    assert (merged["state"], merged["waiting_because"]) == ("running", None)
    assert merged["end"] == ("running" if contact else "not_known")
    # A print that the printer reports is only in the list once it ended.
    assert workshop.to_confirm() == {}

    workshop.end(observed, "19:30")
    assert workshop.to_confirm() == {str(observed): "no_estimate"}


def say_that_it_prints(workshop: Workshop, *, contact: bool) -> None:
    with workshop.factory.begin() as session:
        printer = session.get_one(Printer, workshop.printer_id)
        seen = utc_now() if contact else at("19:20")
        printer.signals = {"status": signal(PrinterStatus.PRINTING, seen)}


def test_merge_2_still_printing_with_one_result(workshop: Workshop) -> None:
    """Route 38: the booked 4 g goes back, and confirming is possible after the end."""
    observed = workshop.observed("Test clip", started="19:00", seen="19:20")
    logged = log_clip(workshop)
    assert workshop.net("Black A") == 179

    merged = workshop.merge(observed, logged)

    assert_waits_again(workshop, merged["id"])
    assert (merged["state"], merged["waiting_because"]) == ("running", "merged")
    refused = workshop.send(observed, "confirm", result="good")
    assert refused.json()["code"] == "still_running"

    workshop.end(observed, "20:10")
    proposal = workshop.form(observed)["proposal"]
    assert (proposal["result"], proposal["lines"][0]["grams"]) == ("good", "4")
    assert proposal["before_the_end"]
    assert workshop.to_confirm() == {str(observed): "merged"}

    workshop.confirm(observed, lines=[workshop.line("Black A", "4")])
    assert workshop.net("Black A") == 179


def twice_recorded(workshop: Workshop, *, second_ended: str | None) -> tuple[UUID, UUID]:
    """Criterion 51: the printer started the clip again without anything idle in between."""
    first = workshop.observed("Test clip", started="19:00", ended="19:30")
    workshop.confirm(first, lines=[workshop.line("Black A", "4")])
    second = workshop.observed(
        "Test clip again",
        started="19:31",
        seen="19:40",
        ended=second_ended,
        possibly_the_same=True,
    )

    return first, second


@pytest.mark.parametrize("second_ended", [None, "20:10"])
def test_merge_of_two_observed_prints_keeps_the_first_address(
    workshop: Workshop, second_ended: str | None
) -> None:
    """Criteria 43 and 51."""
    first, second = twice_recorded(workshop, second_ended=second_ended)
    assert workshop.net("Black A") == 179
    question = workshop.form(second)["same_print"]
    assert (question["kind"], question["other_attempt_id"]) == ("possibly_the_same", str(first))

    merged = workshop.merge(second, first)

    assert merged["id"] == str(first)
    assert workshop.get(second)["id"] == str(first)
    assert_waits_again(workshop, merged["id"])

    if second_ended is None:
        assert merged["state"] == "running"
        workshop.end(first, "20:10")

    assert workshop.get(first)["ended_by"] == at("20:10").isoformat().replace("+00:00", "Z")
    assert workshop.to_confirm() == {str(first): "merged"}
    workshop.confirm(first, lines=[workshop.line("Black A", "4")])
    assert workshop.net("Black A") == 179


def test_merge_5_ended_without_a_result_books_nothing(workshop: Workshop) -> None:
    observed = workshop.observed("Test clip", started="19:00", ended="19:30")
    logged = workshop.client.post(
        ATTEMPTS,
        json={"status": "started", "name": "Test clip", "started_at": at("19:01").isoformat()},
    ).json()

    merged = workshop.merge(observed, logged["id"])

    # Criterion 52: the printer's reports decide, so it ended.
    assert_waits_again(workshop, merged["id"])
    assert (merged["state"], merged["end"]) == ("succeeded", "ended")


def test_merge_6_ended_with_one_result(workshop: Workshop) -> None:
    """Route 20 and criterion 14."""
    workshop.model("Clip")
    plate = workshop.plate("Clip", "02", None)
    observed = workshop.observed("Test clip", started="19:00", ended="19:30")
    parts = [{"revision_id": str(workshop.revisions["Clip"]), "good": 1, "failed": 0}]
    logged = log_clip(
        workshop, plate_id=str(plate), contents=[{**parts[0], "fit": "fit_confirmed"}]
    )
    assert (workshop.good_pieces("Clip"), workshop.fit_of("Clip")) == (1, "fit_confirmed")

    merged = workshop.merge(observed, logged)

    assert_waits_again(workshop, merged["id"])
    assert merged["id"] == str(observed)
    assert merged["plate_id"] == str(plate)
    assert (workshop.good_pieces("Clip"), workshop.fit_of("Clip")) == (0, "untested")
    assert workshop.form(observed)["proposal"]["parts"][0]["fit"] == "fit_confirmed"
    # The other address leads to it, also for a change that comes too late.
    assert workshop.get(logged)["id"] == str(observed)
    late = workshop.send(logged, "confirm", version=1, result="good").json()
    assert (late["code"], late["context"]["attempt_id"]) == ("merged", str(observed))

    workshop.confirm(observed, contents=parts, lines=[workshop.line("Black A", "4")])
    assert workshop.net("Black A") == 179
    assert workshop.good_pieces("Clip") == 1


def test_merge_7_ended_with_two_results_asks_which_one_to_keep(workshop: Workshop) -> None:
    """Route 21: 6 g was booked and 4 g wasn't counted yet."""
    observed = workshop.observed("Test clip", started="19:00", ended="19:30")
    workshop.confirm(observed, lines=[workshop.line("Black A", "6")])
    logged = log_clip(workshop)
    assert workshop.net("Black A") == 177

    asked = workshop.send(observed, "merge", other_attempt_id=logged).json()
    assert asked["code"] == "choose_result"
    assert [one["attempt_id"] for one in asked["context"]["results"]] == [str(observed), logged]
    assert workshop.net("Black A") == 177

    merged = workshop.merge(observed, logged, keep_result=logged)

    assert_waits_again(workshop, merged["id"])
    workshop.confirm(observed, lines=[workshop.line("Black A", "4")])
    assert workshop.net("Black A") == 179


def test_merge_8_ended_without_contact(workshop: Workshop) -> None:
    observed = workshop.observed(
        "Test clip", started="19:00", ended="19:30", state=AttemptState.ENDED_UNKNOWN
    )
    logged = log_clip(workshop)

    merged = workshop.merge(logged, observed)

    assert_waits_again(workshop, merged["id"])
    assert workshop.form(observed)["said"] == "ended_unseen"
    assert workshop.form(observed)["proposal"]["result"] == "good"
    assert merged["waiting_because"] == "merged"


# --- What can come on top -------------------------------------------------------------------------


def test_merge_also_weighed_after_the_end(workshop: Workshop) -> None:
    observed = workshop.observed("Test clip", started="19:00", ended="19:30")
    logged = log_clip(workshop)
    workshop.weigh("Black A", 178, "20:00")

    workshop.merge(observed, logged)

    assert (workshop.net("Black A"), workshop.reserved("Black A")) == (178, ALL_RESERVED)
    assert workshop.new_plates("Black A") == [4]
    workshop.confirm(observed, lines=[workshop.line("Black A", "4")])
    assert workshop.net("Black A") == 178


@pytest.mark.parametrize(("after_g", "left_g"), [("0", 180), ("1", 179)])
def test_merge_also_moves_the_end_past_a_weighing(
    workshop: Workshop, after_g: str, left_g: int
) -> None:
    """Route 39 and criterion 46: never 176 g."""
    observed = workshop.observed("Test clip", started="19:00", ended="19:30")
    logged = log_clip(workshop, ended_at="19:15")
    workshop.weigh("Black A", 180, "19:20")

    workshop.merge(observed, logged)

    [line] = workshop.form(observed)["lines"]
    assert line["question"]["net_g"] == "180"
    unanswered = workshop.send(
        observed, "confirm", result="good", lines=[workshop.line("Black A", "4")]
    )
    assert unanswered.json()["code"] == "weigh_in_during_print"

    workshop.confirm(observed, lines=[workshop.line("Black A", "4", after_weigh_in_g=after_g)])
    assert workshop.net("Black A") == left_g


def test_merge_also_a_spool_changed_during_one_of_them(workshop: Workshop) -> None:
    """Criterion 53."""
    observed = workshop.observed("Plate 01", started="19:45", ended="21:54")
    workshop.swap(1, "Black C", "20:30")
    logged = workshop.log(
        name="Plate 01",
        started_at="19:45",
        ended_at="21:50",
        lines=[workshop.line("Black A", "21.54")],
    )

    workshop.merge(observed, logged["id"])

    lines = workshop.form(observed)["lines"]
    assert [(one["spool"]["label"], one["suggested_g"]) for one in lines] == [
        ("Black A", "21.54"),
        ("Black C", None),
    ]
    assert workshop.net("Black A") == 183
    assert workshop.new_plates("Black A", "Black C") == [0, 0]


def test_merge_also_two_different_spools(workshop: Workshop) -> None:
    observed = workshop.observed("Test clip", started="19:00", ended="19:30")
    logged = log_clip(workshop, lines=[workshop.line("Black C", "4", channel=3)])

    workshop.merge(observed, logged)

    lines = {one["spool"]["label"]: one["suggested_g"] for one in workshop.form(observed)["lines"]}
    assert lines == {"Black C": "4", "Black A": None}
    assert workshop.new_plates("Black A", "Black C") == [0, 0]


def test_merge_also_an_unknown_spool(workshop: Workshop) -> None:
    observed = workshop.observed("Test clip", started="19:00", ended="19:30")
    logged = log_clip(workshop, lines=[{"spool_id": None, "grams": "4"}])

    workshop.merge(observed, logged)

    first, *_ = workshop.form(observed)["lines"]
    assert (first["spool"], first["suggested_g"]) == (None, "4")
    assert workshop.is_held_whole("Black A")


def test_merge_also_an_open_line_and_an_unknown_result(workshop: Workshop) -> None:
    observed = workshop.observed("Test clip", started="19:00", ended="19:30")
    logged = log_clip(workshop, None, result="unknown")

    merged = workshop.merge(observed, logged)

    assert_waits_again(workshop, merged["id"])
    assert workshop.form(observed)["proposal"]["result"] == "unknown"


def test_merge_also_opens_a_plate_of_the_plan(workshop: Workshop) -> None:
    workshop.model("Tests", "Clip", "Sleeve")
    plate = workshop.plate("Tests", "01", "21.54", "Clip", "Sleeve")
    observed = workshop.observed("Plate 01", started="19:45", ended="21:54")
    parts = [
        {"revision_id": str(workshop.revisions[part]), "good": 1, "failed": 0}
        for part in ("Clip", "Sleeve")
    ]
    logged = workshop.log(
        plate_id=str(plate),
        planned_run_id=str(workshop.runs["Plate 01"]),
        started_at="19:45",
        ended_at="21:54",
        contents=parts,
        lines=[workshop.line("Black A", "21.54")],
    )
    assert workshop.reserved("Black A") == 147

    merged = workshop.merge(observed, logged["id"])

    assert merged["planned_run_id"] == str(workshop.runs["Plate 01"])
    assert (workshop.net("Black A"), workshop.reserved("Black A")) == (183, ALL_RESERVED)
    assert workshop.good_pieces("Tests") == 0
    assert [one["good"] for one in workshop.form(observed)["proposal"]["parts"]] == [1, 1]


# --- Only once, whoever asks ----------------------------------------------------------------------


def test_route_23_undo_of_a_merge_gives_both_back(workshop: Workshop) -> None:
    observed = workshop.observed("Test clip", started="19:00", ended="19:30")
    workshop.confirm(observed, lines=[workshop.line("Black A", "6")])
    logged = log_clip(workshop)
    before = workshop.get(observed), workshop.get(logged), workshop.free("Black A")
    merged = workshop.merge(observed, logged, keep_result=logged)

    assert workshop.undo(merged["undo_id"]).status_code == 200

    after = workshop.get(observed), workshop.get(logged), workshop.free("Black A")
    assert [without_numbers(one) for one in after[:2]] == [
        without_numbers(one) for one in before[:2]
    ]
    assert after[2] == before[2]
    assert workshop.to_confirm() == {logged: "same_print"}


def test_restored_confirmation_can_still_be_undone_once(workshop: Workshop) -> None:
    observed = workshop.observed("Test clip", started="19:00", ended="19:30")
    saved = workshop.confirm(observed, lines=[workshop.line("Black A", "6")])
    logged = log_clip(workshop)
    merged = workshop.merge(observed, logged, keep_result=logged)

    assert workshop.undo(merged["undo_id"]).is_success
    restored = workshop.get(observed)
    assert restored["settlement_number"] != saved["settlement_number"]
    assert restored["usage_lines"] == saved["usage_lines"]
    assert restored["undo"]["id"] == saved["undo_id"]
    assert workshop.undo(saved["undo_id"]).is_success
    assert workshop.net("Black A") == 183
    assert workshop.undo(saved["undo_id"]).json()["code"] == "already_undone"


def without_numbers(attempt: dict[str, object]) -> dict[str, object]:
    """An undo is a new version, and its usage a new settlement."""
    return {
        name: value
        for name, value in attempt.items()
        if name not in ("version", "settlement_number")
    }


def test_undo_of_merging_two_observed_prints_gives_each_its_own_job(workshop: Workshop) -> None:
    first, second = twice_recorded(workshop, second_ended=None)
    merged = workshop.merge(second, first)

    # The printer goes on with the second one meanwhile.
    workshop.end(first, "20:10")
    assert workshop.undo(merged["undo_id"]).status_code == 200

    assert (workshop.get(first)["owner_result"], workshop.net("Black A")) == ("good", 179)
    again = workshop.get(second)
    assert (again["state"], again["merge_candidates"]) == ("succeeded", [str(first)])

    with workshop.factory() as session:
        assert session.scalars(select(AttemptJob)).all() == []


def test_a_merge_cannot_be_undone_once_its_form_was_confirmed(workshop: Workshop) -> None:
    observed = workshop.observed("Test clip", started="19:00", ended="19:30")
    merged = workshop.merge(observed, log_clip(workshop))
    workshop.confirm(observed, lines=[workshop.line("Black A", "4")])

    refused = workshop.undo(merged["undo_id"]).json()

    assert (refused["code"], refused["context"]["reason"]) == ("cannot_be_undone", "changed_since")
    assert workshop.net("Black A") == 179


def test_an_old_confirmation_that_arrives_after_the_merge_books_nothing(
    workshop: Workshop,
) -> None:
    """The worked example of the plan: the very first request comes once more."""
    observed = workshop.observed("Test clip", started="19:00", ended="19:30")
    first = {
        "version": workshop.get(observed)["version"],
        "result": "good",
        "lines": [workshop.line("Black A", "6")],
    }
    headers = key()
    url = f"{ATTEMPTS}/{observed}/confirm"
    assert workshop.client.post(url, json=first, headers=headers).status_code == 200
    logged = log_clip(workshop)
    workshop.merge(observed, logged, keep_result=logged)

    assert workshop.client.post(url, json=first, headers=headers).status_code == 200
    assert workshop.net("Black A") == 183

    late = workshop.client.post(url, json=first, headers=key())
    assert late.json()["code"] == "changed_elsewhere"
    assert workshop.net("Black A") == 183


def test_two_devices_merge_the_same_pair_from_both_sides(workshop: Workshop) -> None:
    observed = workshop.observed("Test clip", started="19:00", ended="19:30")
    logged = log_clip(workshop)
    asked = [(str(observed), logged), (logged, str(observed))]
    versions = {one: workshop.get(one)["version"] for one in (str(observed), logged)}

    def merge(pair: tuple[str, str]) -> object:
        return workshop.client.post(
            f"{ATTEMPTS}/{pair[0]}/merge",
            json={"version": versions[pair[0]], "other_attempt_id": pair[1]},
            headers=key(),
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        with unit_of_work(workshop.factory) as holder:
            holder.get(Attempt, min(observed, UUID(logged)), with_for_update=True)
            pending = [pool.submit(merge, pair) for pair in asked]
            wait_until_blocked(workshop.factory)

        answers = [one.result(timeout=20) for one in pending]

    statuses = sorted(answer.status_code for answer in answers)  # type: ignore[attr-defined]
    assert statuses == [200, 409]
    assert workshop.net("Black A") == 183


# --- When the question is asked, and what it stops ------------------------------------------------


def test_the_observed_print_waits_for_the_answer(workshop: Workshop) -> None:
    """Criterion 44: its form can't be saved before the question is answered."""
    workshop.model("Tests")
    plate = workshop.plate("Tests", "01", "21.54")
    logged = workshop.log(
        plate_id=str(plate),
        started_at="19:45",
        ended_at="21:50",
        lines=[workshop.line("Black A", "21.54")],
    )
    observed = workshop.observed("Plate 01", started="19:45", ended="21:54", plate_id=plate)
    assert workshop.net("Black A") == Decimal("161.46")
    assert workshop.to_confirm() == {str(observed): "same_print"}

    refused = workshop.send(
        observed, "confirm", result="good", lines=[workshop.line("Black A", "21.54")]
    )

    assert refused.json()["code"] == "same_print_open"
    assert workshop.net("Black A") == Decimal("161.46")

    workshop.send(observed, "not-the-same", other_attempt_id=logged["id"])
    workshop.confirm(observed, lines=[workshop.line("Black A", "21.54")])
    assert workshop.net("Black A") == Decimal("139.92")


def test_two_prints_is_remembered_and_can_be_undone(workshop: Workshop) -> None:
    observed = workshop.observed("Test clip", started="19:00", ended="19:30")
    workshop.confirm(observed, lines=[workshop.line("Black A", "6")])
    logged = log_clip(workshop)
    answered = workshop.send(logged, "not-the-same", other_attempt_id=str(observed)).json()
    assert workshop.net("Black A") == 173
    assert workshop.get(observed)["merge_candidates"] == []

    workshop.undo(answered["undo_id"])

    # What was booked because of the answer went back, and the question is open again.
    assert workshop.net("Black A") == 177
    assert workshop.get(logged)["waiting_because"] == "same_print"
    assert workshop.get(observed)["merge_candidates"] == [logged]


def test_a_third_print_keeps_it_waiting(workshop: Workshop) -> None:
    """Nothing changes until the last question is answered."""
    clip = workshop.observed("Test clip", started="19:00", ended="19:30")
    workshop.confirm(clip, lines=[workshop.line("Black A", "4")])
    plate = workshop.observed("Plate 01", started="19:45", ended="21:54")
    workshop.confirm(plate, lines=[workshop.line("Black A", "21.54")])
    logged = workshop.log(
        name="Tests",
        started_at="19:20",
        ended_at="21:54",
        lines=[workshop.line("Black A", "21.54")],
    )
    # The longest overlap is asked about first.
    assert logged["merge_candidates"] == [str(plate), str(clip)]

    workshop.send(logged["id"], "not-the-same", other_attempt_id=str(plate))
    assert workshop.net("Black A") == Decimal("157.46")
    assert workshop.get(logged["id"])["waiting_because"] == "same_print"

    workshop.send(logged["id"], "not-the-same", other_attempt_id=str(clip))
    assert workshop.net("Black A") == Decimal("135.92")


def test_criterion_57_other_times_make_the_question_go_away(workshop: Workshop) -> None:
    observed = workshop.observed("Plate 01", started="19:45", ended="21:54")
    workshop.confirm(observed, lines=[workshop.line("Black A", "21.54")])
    logged = workshop.log(
        name="Tests",
        started_at="20:00",
        ended_at="21:30",
        lines=[workshop.line("Black A", "21.54")],
    )
    assert workshop.net("Black A") == Decimal("161.46")
    times = {"started_at": at("22:00").isoformat(), "ended_at": at("23:00").isoformat()}

    moved = workshop.send(logged["id"], "confirm", times=times).json()

    assert workshop.net("Black A") == Decimal("139.92")
    assert (moved["waiting_because"], moved["owner_result"]) == (None, "good")

    # The other way round counts as saving it last: what it booked goes back.
    back = {"started_at": at("20:00").isoformat(), "ended_at": at("21:30").isoformat()}
    again = workshop.send(logged["id"], "confirm", times=back).json()
    assert workshop.net("Black A") == Decimal("161.46")
    assert again["waiting_because"] == "same_print"


def test_criterion_58_a_swap_that_came_up_stops_the_booking(workshop: Workshop) -> None:
    observed = workshop.observed("Plate 01", started="19:45", ended="21:54")
    workshop.confirm(observed, lines=[workshop.line("Black A", "21.54")])
    logged = workshop.log(
        name="Tests",
        started_at="21:30",
        ended_at="22:30",
        lines=[workshop.line("Black A", "21.54")],
    )
    workshop.swap(1, "Black C", "22:10")

    workshop.send(logged["id"], "not-the-same", other_attempt_id=str(observed))

    assert workshop.net("Black A") == Decimal("161.46")
    assert workshop.new_plates("Black A", "Black C") == [0, 0]
    assert workshop.to_confirm() == {logged["id"]: "spool_changed"}
    form = workshop.form(logged["id"])
    assert form["proposal"]["result"] == "good"
    assert [(one["spool"]["label"], one["suggested_g"]) for one in form["lines"]] == [
        ("Black A", "21.54"),
        ("Black C", None),
    ]

    workshop.confirm(
        logged["id"], lines=[workshop.line("Black A", "15"), workshop.line("Black C", "6.54")]
    )
    assert workshop.net("Black A") == Decimal("146.46")
    assert workshop.net("Black C") == Decimal("169.46")


def test_a_weighing_that_was_undone_stops_the_booking(workshop: Workshop) -> None:
    """The saved 6 g was only the part after that weighing, so booking it would lose the rest."""
    weighing = workshop.weigh("Black A", 180, "20:30")
    observed = workshop.observed("Plate 01", started="21:00", ended="21:54")
    workshop.confirm(observed, lines=[workshop.line("Black A", "4")])
    logged = workshop.log(
        name="Tests",
        started_at="20:00",
        ended_at="21:30",
        lines=[workshop.line("Black A", "18", after_weigh_in_g="6")],
    )
    workshop.undo_weighing(weighing)
    left = workshop.net("Black A")

    workshop.send(logged["id"], "not-the-same", other_attempt_id=str(observed))

    assert workshop.net("Black A") == left
    assert workshop.get(logged["id"])["waiting_because"] == "changed"
    # The reason is gone by now, so it only waits for "Confirm print".
    assert workshop.to_confirm() == {logged["id"]: "not_confirmed"}


def test_an_answered_weighing_and_one_after_the_print_are_no_obstacle(workshop: Workshop) -> None:
    workshop.weigh("Black A", 180, "20:30")
    observed = workshop.observed("Plate 01", started="21:00", ended="21:54")
    workshop.confirm(observed, lines=[workshop.line("Black A", "4")])
    logged = workshop.log(
        name="Tests",
        started_at="20:00",
        ended_at="21:30",
        lines=[workshop.line("Black A", "18", after_weigh_in_g="6")],
    )
    assert workshop.net("Black A") == 176

    workshop.send(logged["id"], "not-the-same", other_attempt_id=str(observed))

    assert workshop.net("Black A") == 170


def test_own_and_demo_prints_never_overlap(workshop: Workshop) -> None:
    observed = workshop.observed("Test clip", started="19:00", ended="19:30")

    with workshop.factory.begin() as session:
        session.get_one(Attempt, observed).simulated = True

    logged = log_clip(workshop)

    assert workshop.get(logged)["merge_candidates"] == []

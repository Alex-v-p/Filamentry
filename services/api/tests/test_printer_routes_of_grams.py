"""Every row of "Every route of the grams" in D6 that is about saving a result.

One test per row, with the numbers of the spec: Black A has 183 g, with 27 g reserved for plate 01
and 147 g for the rear sleeve. Every request is sent twice (``Workshop._twice``), so each test also
shows that a repeat changes nothing. The rows about linking, merging and removing are in
``test_printer_merges.py`` and ``test_printer_removing.py``.
"""

from datetime import timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest

from filamentry.printer import print_times
from filamentry.printer.contracts import AttemptState
from tests.filament_scene import at
from tests.test_printer_results_support import ATTEMPTS, Workshop, key, workshop

pytestmark = pytest.mark.postgres
__all__ = ["workshop"]

ESTIMATE = Decimal("21.54")
AFTER_PLATE_01 = Decimal("161.46")


def amounts(workshop: Workshop, spool: str = "Black A") -> tuple[object, object, object]:
    """On the spool, listed as reserved, and what new plates can get."""
    free = workshop.free(spool)

    return free.net_g, free.listed_g, free.new_plates_g


@pytest.fixture
def plate_01(workshop: Workshop) -> UUID:
    """Clip and sleeve tests, 21.54 g, planned on Black A."""
    workshop.model("Tests", "Clip", "Sleeve")

    return workshop.plate("Tests", "01", "21.54", "Clip", "Sleeve")


@pytest.fixture
def printed(workshop: Workshop, plate_01: UUID) -> UUID:
    """Plate 01 as planned, finished and not confirmed yet."""
    return workshop.observed(
        "Plate 01", started="19:45", ended="21:54", plate_id=plate_01, run="Plate 01"
    )


def pieces(workshop: Workshop, clip: int = 1, sleeve: int = 1) -> list[dict[str, Any]]:
    return [
        {"revision_id": str(workshop.revisions[part]), "good": good, "failed": 1 - good}
        for part, good in (("Clip", clip), ("Sleeve", sleeve))
    ]


# --- Confirming -----------------------------------------------------------------------------------


def test_route_01_good_on_the_planned_spool(workshop: Workshop, printed: UUID) -> None:
    lines = [workshop.line("Black A", "21.54", provenance="manual")]
    saved = workshop.confirm(printed, contents=pieces(workshop), lines=lines)

    assert amounts(workshop) == (AFTER_PLATE_01, 147, Decimal("14.46"))
    assert (saved["owner_result"], saved["settlement_complete"]) == ("good", True)
    assert workshop.good_pieces("Tests") == 2
    assert workshop.to_confirm() == {}


@pytest.mark.parametrize("result", ["failed", "cancelled"])
def test_route_02_failed_or_cancelled_takes_off_what_was_typed(
    workshop: Workshop, printed: UUID, result: str
) -> None:
    saved = workshop.confirm(
        printed, result, contents=pieces(workshop, 0, 0), lines=[workshop.line("Black A", "9")]
    )

    assert amounts(workshop) == (174, 147, 27)
    # Criterion 15: a cancelled print is never shown as failed.
    assert saved["owner_result"] == result
    assert workshop.good_pieces("Tests") == 0


def test_route_03_partly_good_books_the_whole_plate_once(workshop: Workshop, printed: UUID) -> None:
    saved = workshop.confirm(
        printed,
        "partly_good",
        contents=pieces(workshop, 1, 0),
        lines=[workshop.line("Black A", "21.54")],
    )

    assert amounts(workshop) == (AFTER_PLATE_01, 147, Decimal("14.46"))
    assert (saved["owner_result"], workshop.good_pieces("Tests")) == ("partly_good", 1)


def test_route_04_unknown_grams_keep_the_spool_until_it_is_weighed(
    workshop: Workshop, printed: UUID
) -> None:
    saved = workshop.confirm(printed, lines=[workshop.line("Black A", None)])

    assert amounts(workshop) == (183, 174, 0)
    assert workshop.free("Black A").is_upper_bound
    assert workshop.to_confirm() == {saved["id"]: "spool_still_open"}

    workshop.weigh("Black A", 160, "22:30")
    assert amounts(workshop) == (160, 147, 13)


def test_route_05_grams_with_an_unknown_result_are_booked_and_hold_nothing(
    workshop: Workshop, printed: UUID
) -> None:
    """Criterion 24."""
    saved = workshop.confirm(printed, "unknown", lines=[workshop.line("Black A", "21.54")])

    assert amounts(workshop) == (AFTER_PLATE_01, 147, Decimal("14.46"))
    assert workshop.good_pieces("Tests") == 0
    assert workshop.to_confirm() == {saved["id"]: "result_not_known"}


def test_route_06_an_unknown_result_without_grams_keeps_everything(
    workshop: Workshop, printed: UUID
) -> None:
    saved = workshop.confirm(printed, "unknown", lines=[workshop.line("Black A", None)])

    assert workshop.free("Black A").new_plates_g == 0
    assert workshop.free("Black A").listed_g == 174
    assert workshop.to_confirm() == {saved["id"]: "result_not_known"}

    workshop.weigh("Black A", 160, "22:30")
    assert amounts(workshop) == (160, 147, 13)


def test_route_07_grams_on_an_unknown_spool_stay_with_the_print(workshop: Workshop) -> None:
    """Criterion 25."""
    unknown = [{"spool_id": None, "channel": None, "grams": "6"}]
    logged = workshop.log(name="Desk hook", lines=unknown)

    assert [workshop.net(one) for one in workshop.spools] == [183, 176, 584]
    # 30 December: "A print logged by hand without a spool holds NO spool."
    assert not any(workshop.is_held_whole(one) for one in workshop.spools)
    assert workshop.to_confirm() == {logged["id"]: "spool_unknown"}

    # 0 g says that there was no other spool.
    nothing = [{**unknown[0], "grams": "0"}]
    workshop.confirm(logged["id"], lines=nothing, corrects=logged["settlement_number"])
    assert not any(workshop.is_held_whole(one) for one in workshop.spools)
    assert workshop.to_confirm() == {}


def test_route_08_the_spool_is_chosen_later(workshop: Workshop) -> None:
    logged = workshop.log(
        name="Clip",
        started_at="19:00",
        ended_at="19:30",
        lines=[{"spool_id": None, "grams": "6"}],
    )

    workshop.confirm(
        logged["id"],
        lines=[workshop.line("Black C", "6")],
        corrects=logged["settlement_number"],
    )

    assert workshop.net("Black C") == 170
    assert not workshop.is_held_whole("Black A")


def test_route_09_and_41_another_spool_than_planned(workshop: Workshop, plate_01: UUID) -> None:
    """Criterion 45: 27 g is held on the spool that is used, and the plate's own stays."""
    workshop.swap(1, "Black C", "19:00")
    printed = workshop.observed(
        "Plate 01", started="19:45", ended="21:54", plate_id=plate_01, run="Plate 01"
    )
    assert workshop.reserved("Black A") == 174
    assert workshop.free("Black C").listed_g == 189
    assert workshop.free("Black C").short_g == 13

    workshop.confirm(printed, lines=[workshop.line("Black C", "21.54")])

    assert amounts(workshop, "Black C") == (Decimal("154.46"), 162, 0)
    assert amounts(workshop) == (183, 147, 36)


def test_route_10_a_second_spool_is_added(workshop: Workshop, printed: UUID) -> None:
    lines = [workshop.line("Black A", "12"), workshop.line("Black C", None)]
    first = workshop.confirm(printed, lines=lines)

    assert workshop.net("Black A") == 171
    assert workshop.is_held_whole("Black C")

    workshop.confirm(printed, lines=lines[:1], corrects=first["settlement_number"])
    assert not workshop.is_held_whole("Black C")
    assert workshop.net("Black C") == 176


def test_route_11_more_than_the_spool_should_hold(workshop: Workshop, printed: UUID) -> None:
    preview = workshop.send(
        printed, "confirm/preview", result="good", lines=[workshop.line("Black A", "240")]
    ).json()
    [effect] = [one for one in preview["spools"] if one["spool"]["label"] == "Black A"]
    assert effect["over_by_g"] == "57"

    workshop.confirm(printed, lines=[workshop.line("Black A", "240")])
    assert workshop.net("Black A") == -57


def test_quick_preview_warns_before_consent_to_negative_stock(
    workshop: Workshop, printed: UUID
) -> None:
    lines = [workshop.line("Black A", "240")]
    preview = workshop.send(
        printed, "confirm/preview", patch=True, result="good", lines=lines
    ).json()
    assert any(spool["over_by_g"] == "57" for spool in preview["spools"])
    [token] = preview["overdraw_tokens"]
    assert workshop.net("Black A") == 183
    refused = workshop.send(printed, "confirm", patch=True, result="good", lines=lines)
    assert refused.status_code == 409
    assert workshop.net("Black A") == 183
    saved = workshop.send(
        printed, "confirm", patch=True, result="good", lines=lines, override_tokens=[token]
    )
    assert saved.is_success, saved.text
    assert workshop.net("Black A") == -57


# --- Weighed before, during and after -------------------------------------------------------------


def test_route_14_and_15_weighed_after_the_print(workshop: Workshop, printed: UUID) -> None:
    """Criterion 48: the weighing says 22 g, and nothing comes off again."""
    workshop.weigh("Black A", 161, "22:30")
    assert amounts(workshop)[:2] == (161, 174)
    [line] = workshop.form(printed)["lines"]
    assert (line["suggested_g"], line["origin"]) == ("22", "measured")

    workshop.confirm(printed, lines=[workshop.line("Black A", "22", provenance="measured")])
    assert amounts(workshop) == (161, 147, 14)


@pytest.mark.parametrize(("known", "rest"), [("5", "7"), ("12", "0"), ("15", None), (None, None)])
def test_a_weighing_fills_in_only_what_the_other_lines_of_the_spool_leave(
    workshop: Workshop, printed: UUID, known: str | None, rest: str | None
) -> None:
    """Two colours from Black A, and 12 g came off it in all."""
    first, second = workshop.line("Black A", known), workshop.line("Black A", None, channel=2)
    saved = workshop.confirm(printed, lines=[first, second])
    workshop.weigh("Black A", 171, "22:30")

    lines = {
        line["channel"]: (line["suggested_g"], line["origin"])
        for line in workshop.form(printed)["lines"]
        if line["spool"] is not None and line["spool"]["label"] == "Black A"
    }
    assert lines[2] == (rest, None if rest is None else "measured")
    assert lines[1] == (known, None if known is None else "typed")

    if rest is None:
        return

    # What is filled in can be saved as it stands.
    measured = workshop.line("Black A", rest, channel=2, provenance="measured")
    workshop.confirm(printed, lines=[first, measured], corrects=saved["settlement_number"])
    assert workshop.net("Black A") == 171


def test_route_16_weighed_during_the_print(workshop: Workshop) -> None:
    """Criterion 35, with Black A at 192 g."""
    workshop.weigh("Black A", 192, "09:00")
    label = workshop.observed("Label", started="18:01", ended="19:30")
    workshop.weigh("Black A", 180, "18:40")
    [line] = workshop.form(label)["lines"]
    assert line["question"]["net_g"] == "180"
    assert (line["question"]["first_part_g"], line["question"]["seen_running"]) == ("12", True)
    assert workshop.to_confirm() == {str(label): "weighed_in_between"}

    refused = workshop.send(label, "confirm", result="good", lines=[workshop.line("Black A", "18")])
    assert refused.json()["code"] == "weigh_in_during_print"
    assert workshop.net("Black A") == 180

    not_known = workshop.line("Black A", "18", part_after_unknown=True)
    saved = workshop.confirm(label, lines=[not_known])
    assert (workshop.net("Black A"), workshop.free("Black A").is_upper_bound) == (180, True)
    assert workshop.free("Black A").new_plates_g == 0
    assert workshop.to_confirm() == {}

    # Route 27: "No", and 6 g came off after the weighing.
    workshop.confirm(
        label,
        lines=[workshop.line("Black A", "18", after_weigh_in_g="6")],
        corrects=saved["settlement_number"],
    )
    assert (workshop.net("Black A"), workshop.free("Black A").is_upper_bound) == (174, False)


def test_a_weighing_during_the_print_with_only_the_part_after_it(workshop: Workshop) -> None:
    """The first part isn't known: "At least 6 g", and the spool is free."""
    label = workshop.observed("Label", started="18:01", ended="19:30")
    workshop.weigh("Black A", 180, "18:40")

    workshop.confirm(label, lines=[workshop.line("Black A", None, after_weigh_in_g="6")])

    assert workshop.net("Black A") == 174
    assert not workshop.is_held_whole("Black A")
    assert workshop.to_confirm() == {}


# --- Logging by hand ------------------------------------------------------------------------------


def test_route_17_logged_without_a_plate(workshop: Workshop) -> None:
    workshop.log(
        name="Clip", started_at="19:00", ended_at="19:30", lines=[workshop.line("Black C", "6")]
    )
    assert workshop.net("Black C") == 170

    unknown = workshop.log(
        name="Hook", started_at="20:00", ended_at="20:30", lines=[workshop.line("Black C", None)]
    )
    assert workshop.free("Black C").new_plates_g == 0
    assert workshop.to_confirm() == {unknown["id"]: "spool_still_open"}


def test_route_18_a_logged_plate_of_the_plan(workshop: Workshop, plate_01: UUID) -> None:
    """Criterion 26: the same as confirming it."""
    workshop.log(
        plate_id=str(plate_01),
        planned_run_id=str(workshop.runs["Plate 01"]),
        started_at="19:45",
        ended_at="21:54",
        contents=pieces(workshop),
        lines=[workshop.line("Black A", "21.54", provenance="manual")],
    )

    assert amounts(workshop) == (AFTER_PLATE_01, 147, Decimal("14.46"))
    assert workshop.good_pieces("Tests") == 2


def test_route_19_still_printing_holds_its_spool_until_it_is_finished(workshop: Workshop) -> None:
    started = workshop.client.post(
        "/api/v1/printer/attempts",
        json={
            "status": "started",
            "name": "Hook",
            "started_at": at("18:00").isoformat(),
            "lines": [workshop.line("Black C", None)],
        },
    ).json()
    assert workshop.free("Black C").new_plates_g == 0
    assert not workshop.is_held_whole("Black A")
    assert workshop.to_confirm() == {started["id"]: "still_printing"}

    # Its start and note can change while it goes on, but an end needs a result.
    earlier = {"started_at": at("17:30").isoformat(), "ended_at": None}
    changed = workshop.send(started["id"], "confirm", times=earlier, notes="Slow").json()
    assert (changed["state"], changed["notes"]) == ("running", "Slow")
    ended = {**earlier, "ended_at": at("20:00").isoformat()}
    refused = workshop.send(started["id"], "confirm", times=ended).json()
    assert refused["code"] == "still_running"

    # "Enter grams" also says that it ended.
    times = {"started_at": at("18:00").isoformat(), "ended_at": at("20:00").isoformat()}
    saved = workshop.confirm(started["id"], times=times, lines=[workshop.line("Black C", "6")])
    assert (workshop.net("Black C"), saved["state"]) == (170, "succeeded")
    assert workshop.to_confirm() == {}


@pytest.mark.parametrize(
    "fields",
    [
        {
            "result": "good",
            "started_at": at("19:28").isoformat(),
            "ended_at": at("19:31").isoformat(),
        },
        {"result": "good", "started_at": at("19:31").isoformat()},
        {
            "status": "started",
            "started_at": (at("19:35") + timedelta(seconds=1)).isoformat(),
        },
    ],
    ids=["future-end", "future-start-without-end", "future-start-still-printing"],
)
def test_logging_a_future_time_leaves_the_print_and_spool_unchanged(
    workshop: Workshop, monkeypatch: pytest.MonkeyPatch, fields: dict[str, str]
) -> None:
    monkeypatch.setattr(print_times, "utc_now", lambda: at("19:30"))
    before = workshop.everything()
    answer = workshop.client.post(
        ATTEMPTS,
        headers=key(),
        json={
            "name": "Synthetic hook",
            **fields,
            "lines": [workshop.line("Black C", None if "status" in fields else "1")],
        },
    )

    assert answer.status_code == 422, answer.text
    assert answer.json()["code"] == "in_the_future"
    assert workshop.everything() == before


def test_logging_a_running_print_allows_five_minutes_of_clock_skew(
    workshop: Workshop, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(print_times, "utc_now", lambda: at("19:30"))
    answer = workshop.client.post(
        ATTEMPTS,
        headers=key(),
        json={
            "status": "started",
            "name": "Synthetic hook",
            "started_at": at("19:35").isoformat(),
            "lines": [workshop.line("Black C", None)],
        },
    )

    assert answer.status_code == 201, answer.text
    assert answer.json()["state"] == "running"


def test_confirming_a_running_print_requires_a_start_that_has_passed(
    workshop: Workshop, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(print_times, "utc_now", lambda: at("19:30"))
    started = workshop.log(
        result=None,
        status="started",
        name="Synthetic hook",
        started_at="19:35",
        lines=[workshop.line("Black C", None)],
    )
    before = workshop.everything()
    lines = [workshop.line("Black C", "6")]

    answer = workshop.send(started["id"], "confirm", result="good", lines=lines)

    assert answer.status_code == 422, answer.text
    assert answer.json()["code"] == "in_the_future"
    assert workshop.everything() == before

    corrected = {"started_at": at("19:25").isoformat(), "ended_at": None}
    saved = workshop.confirm(started["id"], times=corrected, lines=lines)

    assert saved["state"] == "succeeded"
    assert workshop.net("Black C") == 170


def test_a_print_logged_with_a_result_but_no_times_has_ended(workshop: Workshop) -> None:
    """Criterion 50."""
    workshop.log(name="Desk hook", lines=[{"spool_id": None, "grams": None}])
    # 30 December: "A print logged by hand without a spool holds NO spool."
    assert not any(workshop.is_held_whole(one) for one in workshop.spools)

    with workshop.factory.begin() as session:
        workshop.weigh_now(session, "Black C", 170)

    assert not workshop.is_held_whole("Black C")
    assert not workshop.is_held_whole("Black A")


# --- Changing a saved print -----------------------------------------------------------------------


def test_route_24_25_and_26_changing_what_was_booked(workshop: Workshop) -> None:
    clip = workshop.observed("Test clip", started="19:00", ended="19:30")
    first = workshop.confirm(clip, lines=[workshop.line("Black A", "4")])
    assert workshop.net("Black A") == 179

    second = workshop.confirm(
        clip, lines=[workshop.line("Black A", "6")], corrects=first["settlement_number"]
    )
    assert workshop.net("Black A") == 177

    # An old form decides nothing.
    outdated = workshop.send(
        clip,
        "confirm",
        lines=[workshop.line("Black A", "9")],
        corrects=first["settlement_number"],
    )
    assert outdated.json()["code"] == "settlement_outdated"

    third = workshop.confirm(
        clip, lines=[workshop.line("Black C", "6")], corrects=second["settlement_number"]
    )
    assert (workshop.net("Black A"), workshop.net("Black C")) == (183, 170)

    workshop.confirm(
        clip, lines=[workshop.line("Black C", None)], corrects=third["settlement_number"]
    )
    assert amounts(workshop, "Black C") == (176, 162, 0)
    assert workshop.free("Black C").is_upper_bound


def test_route_28_only_the_result_changes(workshop: Workshop, printed: UUID) -> None:
    workshop.confirm(printed, contents=pieces(workshop), lines=[workshop.line("Black A", "21.54")])

    changed = workshop.confirm(printed, "unknown")

    assert amounts(workshop) == (AFTER_PLATE_01, 147, Decimal("14.46"))
    assert workshop.good_pieces("Tests") == 0
    assert workshop.to_confirm() == {str(printed): "result_not_known"}
    assert changed["contents"][0]["good"] is None


def test_route_35_undo_of_confirming(workshop: Workshop, printed: UUID) -> None:
    before = workshop.free("Black A")
    saved = workshop.confirm(
        printed, contents=pieces(workshop), lines=[workshop.line("Black A", "21.54")]
    )

    assert workshop.undo(saved["undo_id"]).status_code == 200

    assert workshop.free("Black A") == before
    assert workshop.good_pieces("Tests") == 0
    assert workshop.to_confirm() == {str(printed): None}
    assert workshop.undo(saved["undo_id"]).json()["code"] == "already_undone"


def test_route_35_undo_of_logging_hides_the_print(workshop: Workshop) -> None:
    logged = workshop.log(
        name="Clip", started_at="19:00", ended_at="19:30", lines=[workshop.line("Black C", "6")]
    )

    assert workshop.undo(logged["undo_id"]).status_code == 200

    assert workshop.net("Black C") == 176
    assert workshop.client.get("/api/v1/printer/attempts").json()["total"] == 0


def test_undo_of_a_correction_books_the_first_answer_again(workshop: Workshop) -> None:
    clip = workshop.observed("Test clip", started="19:00", ended="19:30")
    first = workshop.confirm(clip, lines=[workshop.line("Black A", "4")])
    second = workshop.confirm(
        clip, "failed", lines=[workshop.line("Black A", "6")], corrects=first["settlement_number"]
    )

    assert workshop.undo(second["undo_id"]).status_code == 200

    again = workshop.get(clip)
    assert (workshop.net("Black A"), again["owner_result"]) == (179, "good")
    assert again["usage_lines"][0]["grams"] == "4"


def test_an_undo_is_refused_once_the_print_changed(workshop: Workshop, printed: UUID) -> None:
    saved = workshop.confirm(printed, lines=[workshop.line("Black A", "21.54")])
    workshop.confirm(
        printed, lines=[workshop.line("Black A", "20")], corrects=saved["settlement_number"]
    )

    refused = workshop.undo(saved["undo_id"]).json()

    assert (refused["code"], refused["context"]["reason"]) == ("cannot_be_undone", "changed_since")
    assert workshop.net("Black A") == 163


# --- A spool that was changed during the print ----------------------------------------------------


def test_route_37_a_swap_during_the_print(workshop: Workshop) -> None:
    """Criterion 41: both spools are held, and each needs its own grams."""
    workshop.weigh("Black A", 192, "09:00")
    label = workshop.observed("Label", started="18:01", ended="18:36", state=AttemptState.FAILED)
    workshop.swap(1, "Black C", "18:10")

    lines = workshop.form(label)["lines"]
    assert [(one["spool"]["label"], one["suggested_g"]) for one in lines] == [
        ("Black A", None),
        ("Black C", None),
    ]
    assert lines[0]["in_slot_until"] == lines[1]["in_slot_from"]
    assert workshop.new_plates("Black A", "Black C") == [0, 0]
    assert workshop.to_confirm() == {str(label): "spool_changed"}

    workshop.confirm(
        label, "failed", lines=[workshop.line("Black A", "6"), workshop.line("Black C", "3")]
    )
    assert amounts(workshop) == (186, 174, 12)
    assert amounts(workshop, "Black C") == (173, 162, 11)


def test_a_weighing_is_not_filled_in_twice_for_a_spool_from_two_slots(workshop: Workshop) -> None:
    """Both lines are from Black A, and 12 g came off it in all."""
    workshop.weigh("Black A", 192, "09:00")
    label = workshop.observed("Label", 1, 2, started="18:01", ended="18:36")
    workshop.swap(2, "Black A", "18:10")
    workshop.weigh("Black A", 180, "19:00")

    lines = [
        (one["channel"], one["suggested_g"])
        for one in workshop.form(label)["lines"]
        if one["spool"] is not None and one["spool"]["label"] == "Black A"
    ]

    assert lines == [(1, None), (2, None)]


def test_a_plate_with_a_swap_names_the_estimate_for_both_together(
    workshop: Workshop, printed: UUID
) -> None:
    """Criterion 42."""
    workshop.swap(1, "Black C", "20:30")

    lines = workshop.form(printed)["lines"]

    assert [one["empty_because"] for one in lines] == ["changed_during_print"] * 2
    assert [one["together_estimate_g"] for one in lines] == ["21.54"] * 2
    assert workshop.to_confirm() == {str(printed): "spool_changed"}


def test_route_44_a_swap_that_is_entered_after_confirming(
    workshop: Workshop, printed: UUID
) -> None:
    saved = workshop.confirm(printed, lines=[workshop.line("Black A", "21.54")])
    workshop.swap(1, "Black C", "20:30")
    workshop.read_usage_again(printed)

    assert workshop.net("Black A") == AFTER_PLATE_01
    assert workshop.free("Black C").new_plates_g == 0
    assert workshop.to_confirm() == {str(printed): "spool_changed"}
    lines = workshop.form(printed)["lines"]
    assert [(one["spool"]["label"], one["suggested_g"]) for one in lines] == [
        ("Black A", "21.54"),
        ("Black C", None),
    ]

    workshop.confirm(
        printed,
        lines=[workshop.line("Black A", "15"), workshop.line("Black C", "6.54")],
        corrects=saved["settlement_number"],
    )
    assert (workshop.net("Black A"), workshop.net("Black C")) == (168, Decimal("169.46"))


def test_route_42_undoing_the_weighing_that_settled_a_line(
    workshop: Workshop, printed: UUID
) -> None:
    workshop.confirm(printed, lines=[workshop.line("Black A", None)])
    weighing = workshop.weigh("Black A", 160, "22:30")
    workshop.read_usage_again(printed)
    assert workshop.to_confirm() == {}

    workshop.undo_weighing(weighing)
    workshop.read_usage_again(printed)

    assert workshop.free("Black A").new_plates_g == 0
    assert workshop.to_confirm() == {str(printed): "spool_still_open"}


# --- Nothing saved --------------------------------------------------------------------------------


def test_route_36_a_form_that_is_not_saved_changes_nothing(
    workshop: Workshop, printed: UUID
) -> None:
    """Looking at the form, its effect, "Later" and a refused save."""
    before = amounts(workshop), workshop.to_confirm()
    lines = [workshop.line("Black A", "21.54")]

    workshop.form(printed)
    workshop.send(printed, "confirm/preview", result="good", lines=lines)
    workshop.send(printed, "folded", method="PUT", is_folded=True)
    refused = workshop.send(printed, "confirm", result="partly_good", lines=lines)

    assert refused.json()["code"] == "choose_parts"
    assert (amounts(workshop), workshop.to_confirm()) == before
    assert workshop.get(printed)["owner_result"] is None

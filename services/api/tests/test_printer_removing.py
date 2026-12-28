"""Hiding a print that was logged by hand and putting it back; linking and unlinking with their
reservations (D6, rows 29 to 34, 41 and 43, "Remove from history")."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest

from filamentry.activity import sentences
from filamentry.core.database import unit_of_work
from filamentry.printer.contracts import AttemptState
from filamentry.printer.models import Attempt
from tests.test_printer_results_support import Workshop, workshop

pytestmark = pytest.mark.postgres
__all__ = ["workshop"]


@pytest.fixture
def plate_01(workshop: Workshop) -> UUID:
    workshop.model("Tests")

    return workshop.plate("Tests", "01", "21.54")


def log_plate(workshop: Workshop, plate_id: UUID, grams: str | None = "21.54") -> str:
    logged = workshop.log(
        plate_id=str(plate_id),
        planned_run_id=str(workshop.runs["Plate 01"]),
        started_at="19:45",
        ended_at="21:54",
        contents=[{"revision_id": str(workshop.revisions["Tests"]), "good": 1, "failed": 0}],
        lines=[workshop.line("Black A", grams)],
    )

    return str(logged["id"])


# --- Removing -------------------------------------------------------------------------------------


def test_route_33_and_34_removed_and_put_back(workshop: Workshop, plate_01: UUID) -> None:
    """Criterion 28: the same counts and grams as before."""
    logged = log_plate(workshop, plate_01)
    before = workshop.free("Black A")
    assert (workshop.net("Black A"), workshop.good_pieces("Tests")) == (Decimal("161.46"), 1)

    removed = workshop.send(logged, "remove").json()

    assert (workshop.net("Black A"), workshop.reserved("Black A")) == (183, 174)
    assert workshop.good_pieces("Tests") == 0
    assert removed["removed_at"] is not None
    assert workshop.client.get("/api/v1/printer/attempts").json()["total"] == 0
    assert workshop.send(logged, "confirm", result="good").json()["code"] == "removed"

    back = workshop.send(logged, "put-back").json()

    assert workshop.free("Black A") == before
    assert workshop.good_pieces("Tests") == 1
    assert back["planned_run_id"] == str(workshop.runs["Plate 01"])
    assert (back["removed_at"], back["owner_result"]) == (None, "good")
    assert workshop.to_confirm() == {}


def test_removing_leaves_a_spool_that_was_weighed_since_alone(
    workshop: Workshop, plate_01: UUID
) -> None:
    logged = log_plate(workshop, plate_01)
    workshop.weigh("Black A", 160, "22:30")

    workshop.send(logged, "remove")
    assert workshop.net("Black A") == 160

    workshop.send(logged, "put-back")
    assert workshop.net("Black A") == 160


def test_the_activity_detail_uses_the_shared_date_for_a_removed_print(
    workshop: Workshop, plate_01: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    logged = log_plate(workshop, plate_01)
    logged_at = datetime(2026, 12, 28, 12, tzinfo=UTC)
    with unit_of_work(workshop.factory) as session:
        attempt = session.get_one(Attempt, UUID(logged))
        attempt.created_at = logged_at
        attempt.logged_on_recording_at = logged_at

    monkeypatch.setattr(sentences, "utc_now", lambda: logged_at)
    removed = workshop.send(logged, "remove")
    assert removed.status_code == 200

    activity = workshop.client.get("/api/v1/activity", params={"action": "attempt.removed"}).json()
    [entry] = activity["items"]
    assert entry["detail"][0]["text"].startswith("Logged by hand on Mon 28 Dec.")


def test_removing_a_print_with_an_open_line_ends_its_hold(workshop: Workshop) -> None:
    logged = workshop.log(
        name="Hook",
        started_at="19:00",
        ended_at="19:30",
        lines=[workshop.line("Black C", None)],
    )
    assert workshop.is_held_whole("Black C")

    workshop.send(logged["id"], "remove")
    assert not workshop.is_held_whole("Black C")

    workshop.send(logged["id"], "put-back")
    assert workshop.is_held_whole("Black C")


def test_a_plate_that_another_print_filled_stays_with_that_one(
    workshop: Workshop, plate_01: UUID
) -> None:
    logged = log_plate(workshop, plate_01)
    workshop.send(logged, "remove")
    other = workshop.observed(
        "Plate 01", started="22:00", ended="23:30", plate_id=plate_01, run="Plate 01"
    )

    back = workshop.send(logged, "put-back").json()

    assert (back["planned_run_id"], back["plate_id"]) == (None, str(plate_01))
    assert workshop.get(other)["planned_run_id"] == str(workshop.runs["Plate 01"])
    assert workshop.net("Black A") == Decimal("161.46")


def test_only_a_print_logged_by_hand_can_be_removed(workshop: Workshop) -> None:
    observed = workshop.observed("Test clip", started="19:00", ended="19:30")

    assert workshop.send(observed, "remove").json()["code"] == "printer_reported_it"


def test_undo_of_removing_puts_it_back(workshop: Workshop, plate_01: UUID) -> None:
    logged = log_plate(workshop, plate_01)
    removed = workshop.send(logged, "remove").json()

    assert workshop.undo(removed["undo_id"]).status_code == 200

    assert workshop.net("Black A") == Decimal("161.46")
    assert workshop.get(logged)["removed_at"] is None


def test_criterion_59_putting_back_never_books_a_second_time(workshop: Workshop) -> None:
    workshop.model("Clip")
    plate = workshop.plate("Clip", "02", None)
    clip: dict[str, Any] = {
        "contents": [{"revision_id": str(workshop.revisions["Clip"]), "good": 1, "failed": 0}]
    }
    lines = [workshop.line("Black A", "4")]
    observed = workshop.observed("Test clip", started="19:00", ended="19:30", plate_id=plate)
    logged = workshop.log(
        plate_id=str(plate), started_at="19:00", ended_at="19:35", lines=lines, **clip
    )
    assert workshop.net("Black A") == 179

    workshop.send(logged["id"], "remove")
    assert workshop.net("Black A") == 183
    workshop.confirm(observed, lines=lines, **clip)
    assert workshop.net("Black A") == 179

    back = workshop.send(logged["id"], "put-back").json()

    assert (workshop.net("Black A"), workshop.good_pieces("Clip")) == (179, 1)
    assert back["waiting_because"] == "same_print"
    assert workshop.to_confirm() == {logged["id"]: "same_print"}

    # "They're two prints": now it is booked, once.
    workshop.send(logged["id"], "not-the-same", other_attempt_id=str(observed))
    assert (workshop.net("Black A"), workshop.good_pieces("Clip")) == (175, 2)


def test_a_print_that_was_not_counted_gives_nothing_back(workshop: Workshop) -> None:
    observed = workshop.observed("Test clip", started="19:00", ended="19:30")
    workshop.confirm(observed, lines=[workshop.line("Black A", "6")])
    logged = workshop.log(
        name="Clip",
        started_at="19:00",
        ended_at="19:35",
        lines=[workshop.line("Black A", "4")],
    )

    workshop.send(logged["id"], "remove")
    assert workshop.net("Black A") == 177

    back = workshop.send(logged["id"], "put-back").json()
    assert (workshop.net("Black A"), back["waiting_because"]) == (177, "same_print")


# --- Linking and unlinking ------------------------------------------------------------------------


def test_route_29_and_31_linking_before_confirming(workshop: Workshop, plate_01: UUID) -> None:
    printed = workshop.observed("Plate 01", started="19:45", ended="21:54")
    assert workshop.is_held_whole("Black A")

    workshop.link(printed, plate_01, "Plate 01")
    assert (workshop.net("Black A"), workshop.reserved("Black A")) == (183, 174)
    assert workshop.new_plates("Black A") == [9]

    unlinked = workshop.unlink(printed)
    assert workshop.reserved("Black A") == 174
    assert workshop.is_held_whole("Black A")

    # Its message offers "Undo".
    workshop.undo(unlinked["undo_id"])
    assert workshop.get(printed)["planned_run_id"] == str(workshop.runs["Plate 01"])
    assert workshop.new_plates("Black A") == [9]


def test_route_30_linking_after_confirming_releases_the_plate(
    workshop: Workshop, plate_01: UUID
) -> None:
    printed = workshop.observed("Plate 01", started="19:45", ended="21:54")
    workshop.confirm(printed, lines=[workshop.line("Black A", "21.54")])
    assert workshop.reserved("Black A") == 174

    linked = workshop.link(printed, plate_01, "Plate 01")

    assert (workshop.net("Black A"), workshop.reserved("Black A")) == (Decimal("161.46"), 147)
    # Good counts every piece of the plate; whether it fits is asked later.
    assert (linked["contents"][0]["good"], linked["contents"][0]["fit"]) == (1, None)
    assert workshop.good_pieces("Tests") == 1


@pytest.mark.parametrize(("grams", "reserved"), [("21.54", 147), ("5", 174)])
def test_route_32_unlinking_after_confirming_reserves_only_what_fits(
    workshop: Workshop, plate_01: UUID, grams: str, reserved: int
) -> None:
    printed = workshop.observed(
        "Plate 01", started="19:45", ended="21:54", plate_id=plate_01, run="Plate 01"
    )
    workshop.confirm(printed, lines=[workshop.line("Black A", grams)])

    workshop.unlink(printed)

    assert workshop.net("Black A") == 183 - Decimal(grams)
    assert workshop.reserved("Black A") == reserved


def test_route_41_without_a_current_estimate_the_whole_spool_is_held(workshop: Workshop) -> None:
    workshop.model("Tests")
    plate = workshop.plate("Tests", "01", None)
    workshop.swap(1, "Black C", "19:00")

    workshop.observed("Plate 01", started="19:45", ended="21:54", plate_id=plate)

    assert workshop.is_held_whole("Black C")
    assert not workshop.is_held_whole("Black A")


def test_route_43_a_plate_that_is_already_printed(workshop: Workshop, plate_01: UUID) -> None:
    first = workshop.observed(
        "Plate 01", started="19:45", ended="21:54", plate_id=plate_01, run="Plate 01"
    )
    workshop.confirm(first, lines=[workshop.line("Black A", "21.54")])

    second = workshop.observed(
        "Again", started="22:00", ended="23:30", plate_id=plate_01, run="Plate 01"
    )

    linked = workshop.get(second)
    assert (linked["plate_id"], linked["planned_run_id"]) == (str(plate_01), None)
    # Held like a print outside the plan: 21.54 g × 1.08 + 3, rounded up.
    assert workshop.reserved("Black A") == 147 + 27
    workshop.confirm(second, lines=[workshop.line("Black A", "21.54")])
    assert workshop.net("Black A") == Decimal("139.92")


def test_what_was_not_counted_as_failed_stays_so_after_linking(
    workshop: Workshop, plate_01: UUID
) -> None:
    """Criterion 15, for a print that is linked later."""
    printed = workshop.observed(
        "Plate 01", started="19:45", ended="21:54", state=AttemptState.CANCELLED
    )
    workshop.confirm(printed, "cancelled", lines=[workshop.line("Black A", "3")])

    linked = workshop.link(printed, plate_01)

    assert linked["owner_result"] == "cancelled"
    assert (linked["contents"][0]["good"], linked["contents"][0]["failed"]) == (0, 1)

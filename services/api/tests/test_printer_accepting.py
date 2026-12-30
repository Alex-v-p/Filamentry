"""The two groups of "Prints to confirm", and "Accept all estimates" with its undo (D6, T12)."""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import ActivityEntry, ActivityFilter, ActivityResult
from filamentry.core.database import unit_of_work
from filamentry.library.models import Model
from filamentry.printer.contracts import AttemptState
from filamentry.printer.models import Attempt, UndoStep
from filamentry.printer.undoing import OFFERED_FOR
from filamentry.spools import service as spools
from tests.test_library_parts import wait_until_blocked
from tests.test_printer_results_support import ATTEMPTS, Workshop, key, workshop

pytestmark = pytest.mark.postgres
__all__ = ["workshop"]


@pytest.fixture
def two_prints(workshop: Workshop) -> tuple[UUID, UUID]:
    """A comb on Black A, and plate 01 of the plan after it."""
    workshop.model("Comb")
    workshop.model("Tests")
    comb = workshop.plate("Comb", "03", "4.5", copies=3)
    tests = workshop.plate("Tests", "01", "21.54")

    return (
        workshop.observed("Comb", started="18:00", ended="19:00", plate_id=comb),
        workshop.observed(
            "Plate 01", started="19:45", ended="21:54", plate_id=tests, run="Plate 01"
        ),
    )


def test_route_12_accepting_books_every_estimate_once(
    workshop: Workshop, two_prints: tuple[UUID, UUID]
) -> None:
    """Criterion 10, with the prints of this workshop."""
    clip = workshop.observed("Test clip", started="22:00", ended="22:30")
    groups = workshop.waiting()
    # Newest end first.
    assert [row["attempt"]["id"] for row in groups["with_estimate"]] == [
        str(one) for one in reversed(two_prints)
    ]
    assert [(one["spool"]["label"], one["grams"]) for one in groups["takes"]] == [
        ("Black A", "26.04")
    ]
    # 27 g of the plate, and 4.5 g × 1.08 + 3 rounded up.
    assert [one["grams"] for one in groups["releases"]] == ["35"]

    done = workshop.accept()

    assert done["accepted"] == [str(one) for one in two_prints]
    assert (workshop.net("Black A"), workshop.reserved("Black A")) == (Decimal("156.96"), 147)
    assert (workshop.good_pieces("Comb"), workshop.good_pieces("Tests")) == (3, 1)
    assert workshop.to_confirm() == {str(clip): "no_estimate"}


def test_t12_undo_takes_back_the_whole_batch(
    workshop: Workshop, two_prints: tuple[UUID, UUID]
) -> None:
    before = workshop.free("Black A")
    done = workshop.accept()

    assert workshop.undo(done["undo_id"]).json()["attempt_ids"] == [
        str(one) for one in sorted(two_prints)
    ]

    assert workshop.free("Black A") == before
    assert (workshop.good_pieces("Comb"), workshop.good_pieces("Tests")) == (0, 0)
    assert workshop.to_confirm() == {str(one): None for one in two_prints}

    with workshop.factory() as session:
        accepted = _entries(session, "ledger.consumed_together")
        undone = _entries(session, "attempt.undone")

    assert [one.result for one in accepted] == [ActivityResult.UNDONE]
    assert [one.summary.partition("\n")[0] for one in undone] == [
        "Undid: Accepted the estimates of 2 prints"
    ]


def _entries(session: Session, action: str) -> list[ActivityEntry]:
    found, _ = activity.list_events(session, ActivityFilter(actions=(action,)), limit=5)

    return found


def test_t12_undo_after_a_weighing_leaves_the_weighed_amount(
    workshop: Workshop, two_prints: tuple[UUID, UUID]
) -> None:
    done = workshop.accept()
    workshop.weigh("Black A", 150, "23:00")

    assert workshop.undo(done["undo_id"]).status_code == 200

    assert workshop.net("Black A") == 150


@pytest.mark.parametrize("change", ["corrected", "linked"])
def test_t12_nothing_goes_back_when_one_of_them_changed(
    workshop: Workshop, two_prints: tuple[UUID, UUID], change: str
) -> None:
    comb, plate_01 = two_prints
    done = workshop.accept()

    if change == "corrected":
        number = workshop.get(comb)["settlement_number"]
        workshop.confirm(comb, lines=[workshop.line("Black A", "5")], corrects=number)
    else:
        workshop.unlink(plate_01)

    before = workshop.everything()

    refused = workshop.undo(done["undo_id"]).json()

    assert (refused["code"], refused["context"]["reason"]) == ("cannot_be_undone", "changed_since")
    assert workshop.everything() == before


def test_t12_group_undo_survives_the_toast(
    workshop: Workshop, two_prints: tuple[UUID, UUID]
) -> None:
    """Quick plan §2, Undo survives the toast. Both prints must still be unchanged."""
    before = workshop.free("Black A")
    done = workshop.accept()

    with workshop.factory.begin() as session:
        session.get_one(UndoStep, UUID(done["undo_id"])).created_at -= OFFERED_FOR * 2

    assert workshop.net("Black A") == Decimal("156.96")
    for attempt_id in two_prints:
        page = workshop.client.get(f"/api/v1/printer/prints/{attempt_id}").json()
        assert page["attempt"]["undo"] == {"kind": "batch", "id": done["undo_id"]}

    assert workshop.undo(done["undo_id"]).json()["attempt_ids"] == [
        str(one) for one in sorted(two_prints)
    ]
    assert workshop.free("Black A") == before
    assert workshop.net("Black A") == 183
    assert workshop.to_confirm() == {str(one): None for one in two_prints}
    assert workshop.undo(done["undo_id"]).json()["code"] == "already_undone"


def test_criterion_55_an_old_list_decides_nothing(
    workshop: Workshop, two_prints: tuple[UUID, UUID]
) -> None:
    """A swap is entered on the computer while the list is open on the phone."""
    comb, plate_01 = two_prints
    on_the_phone = workshop.waiting()["with_estimate"]
    workshop.swap(1, "Black C", "20:30")

    done = workshop.accept(*on_the_phone)

    assert done["accepted"] == [str(comb)]
    assert done["skipped"] == [{"attempt_id": str(plate_01), "reason": "spool_changed"}]
    assert workshop.net("Black A") == Decimal("178.5")
    assert workshop.to_confirm() == {str(plate_01): "spool_changed"}


def test_an_estimate_that_changed_since_is_looked_at_again(
    workshop: Workshop, two_prints: tuple[UUID, UUID]
) -> None:
    comb, plate_01 = two_prints
    on_the_phone = workshop.waiting()["with_estimate"]
    workshop.confirm(comb, notes="Slow", lines=[workshop.line("Black A", "5")])

    done = workshop.accept(*on_the_phone)

    assert done["accepted"] == [str(plate_01)]
    assert [one["reason"] for one in done["skipped"]] == ["already_confirmed"]


def test_an_estimate_that_no_longer_fits_goes_to_the_second_group(workshop: Workshop) -> None:
    """Counted together, oldest end first; its grams aren't counted, and later ones still can."""
    workshop.model("Box")
    large, small = workshop.plate("Box", "1", "100"), workshop.plate("Box", "2", "80")
    first = workshop.observed("One", started="18:00", ended="19:00", plate_id=large)
    second = workshop.observed("Two", started="19:30", ended="20:00", plate_id=large)
    third = workshop.observed("Three", started="20:30", ended="21:00", plate_id=small)

    assert workshop.to_confirm() == {
        str(first): None,
        str(second): "more_than_left",
        str(third): None,
    }


def test_measured_grams_go_before_the_estimate(
    workshop: Workshop, two_prints: tuple[UUID, UUID]
) -> None:
    """J15.31: what a weighing measured is stored, and nothing comes off."""
    comb, plate_01 = two_prints
    workshop.confirm(comb, lines=[workshop.line("Black A", "5")])
    workshop.weigh("Black A", 156, "22:30")
    groups = workshop.waiting()
    [row] = groups["with_estimate"]
    assert (row["lines"][0]["origin"], row["lines"][0]["suggested_g"]) == ("measured", "22")
    assert (groups["takes"], [one["label"] for one in groups["already_weighed"]]) == (
        [],
        ["Black A"],
    )

    workshop.accept()

    assert workshop.net("Black A") == 156
    assert workshop.get(plate_01)["usage_lines"][0]["grams"] == "22"


def test_criterion_40_an_estimate_that_does_not_count_leaves_the_field_empty(
    workshop: Workshop, monkeypatch: pytest.MonkeyPatch
) -> None:
    workshop.model("Tests")
    plate = workshop.plate("Tests", "01", "21.54")
    printed = workshop.observed("Plate 01", started="19:45", ended="21:54", plate_id=plate)

    for state, reason in (("old", "estimate_old"), ("not_confirmed", "estimate_not_confirmed")):
        with workshop.factory.begin() as session:
            attempt = session.get_one(Attempt, printed)
            kept = [{**one, "state": state} for one in attempt.start_estimates or []]
            attempt.start_estimates = kept

        [line] = workshop.form(printed)["lines"]
        assert line["suggested_g"] is None
        assert workshop.to_confirm() == {str(printed): reason}


def test_a_plate_that_gets_another_estimate_later_leaves_the_print_alone(
    workshop: Workshop,
) -> None:
    workshop.model("Tests")
    plate = workshop.plate("Tests", "01", "21.54")
    printed = workshop.observed("Plate 01", started="19:45", ended="21:54", plate_id=plate)
    response = workshop.client.post(
        f"/api/v1/imports/plates/{plate}/estimates",
        json={
            "channels": [{"channel": 1, "material": "PETG", "colour_name": "Black", "grams": "30"}]
        },
        headers=key(),
    )
    assert response.status_code == 201, response.text

    assert workshop.form(printed)["lines"][0]["suggested_g"] == "21.54"


@pytest.mark.parametrize(
    ("state", "reason"),
    [
        (AttemptState.FAILED, "no_estimate"),
        (AttemptState.CANCELLED, "no_estimate"),
        (AttemptState.ENDED_UNKNOWN, "result_not_known"),
    ],
)
def test_only_a_finished_print_is_accepted_with_its_estimate(
    workshop: Workshop, state: AttemptState, reason: str
) -> None:
    workshop.model("Tests")
    plate = workshop.plate("Tests", "01", "21.54")
    printed = workshop.observed(
        "Plate 01", started="19:45", ended="21:54", plate_id=plate, state=state
    )

    [line] = workshop.form(printed)["lines"]
    # It comes back when the owner says that it was good after all.
    assert (line["suggested_g"], line["estimate_g"]) == (None, "21.54")
    assert workshop.to_confirm() == {str(printed): reason}


def test_accepting_beside_a_confirmation_with_a_fit_never_locks_in_a_circle(
    workshop: Workshop, two_prints: tuple[UUID, UUID]
) -> None:
    comb, _ = two_prints
    rows = workshop.waiting()["with_estimate"]
    prints = [
        {
            "attempt_id": row["attempt"]["id"],
            "version": row["attempt"]["version"],
            "basis": row["basis"],
        }
        for row in rows
    ]
    form = {
        "version": workshop.get(comb)["version"],
        "result": "good",
        "contents": [
            {
                "revision_id": str(workshop.revisions["Comb"]),
                "good": 3,
                "failed": 0,
                "fit": "fit_confirmed",
            }
        ],
        "lines": [workshop.line("Black A", "5")],
    }

    with ThreadPoolExecutor(max_workers=2) as pool:
        with unit_of_work(workshop.factory) as holder:
            holder.get(Model, workshop.models["Comb"], with_for_update=True)
            pending = [
                pool.submit(
                    workshop.client.post,
                    f"{ATTEMPTS}/accept-estimates",
                    json={"prints": prints},
                    headers=key(),
                ),
                pool.submit(
                    workshop.client.post, f"{ATTEMPTS}/{comb}/confirm", json=form, headers=key()
                ),
            ]
            wait_until_blocked(workshop.factory)

        answers = [one.result(timeout=20) for one in pending]

    assert {answer.status_code for answer in answers} <= {200, 409}
    # Whoever came first, the comb came off once.
    assert workshop.net("Black A") in (Decimal("156.96"), Decimal("156.46"))


def test_route_13_accepting_two_colours_without_the_waste(workshop: Workshop) -> None:
    """Criteria 32 and 39: the note stands with both spools, from the form to the ledger."""
    workshop.model("Label")
    plate = workshop.two_colour_plate("Label", "01")
    label = workshop.observed("Label", 1, 2, started="19:00", ended="20:00", plate_id=plate)
    workshop.leave_out_waste(label)
    expected = [("Black A", "2.1", True), ("White", "5.9", True)]
    assert [_with_waste(one) for one in workshop.form(label)["lines"]] == expected
    [row] = workshop.waiting()["with_estimate"]
    assert [_with_waste(one) for one in row["lines"]] == expected

    assert workshop.accept()["accepted"] == [str(label)]

    assert (workshop.net("Black A"), workshop.net("White")) == (Decimal("180.9"), Decimal("578.1"))

    with workshop.factory() as session:
        booked = spools.attempt_usage(session, label).lines
        assert [(one.grams, one.waste_missing) for one in booked] == [
            (Decimal("2.1"), True),
            (Decimal("5.9"), True),
        ]


def _with_waste(line: dict[str, Any]) -> tuple[str, str, bool]:
    return line["spool"]["label"], line["suggested_g"], line["waste_missing"]

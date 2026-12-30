"""The open line "Unknown spool" of a print from a slot of which nobody knows the content.

The printer named the slot, so no other slot is guessed (D6, "Filament lines"). A confirmation that
says nothing about it leaves the line open (D4, "Unknown spool"), and everything that shows the
print can stand a line without a spool and without grams.
"""

from typing import Any
from uuid import UUID

import pytest
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.signals import Provenance
from filamentry.printer import completion
from filamentry.printer.contracts import Capability, CapabilitySupport
from filamentry.printer.models import Printer
from filamentry.spools import service as spools
from filamentry.spools.contracts import SlotChange, SlotKind, UsageLine
from filamentry.spools.print_contracts import UsageMove
from tests.filament_scene import at
from tests.test_printer_results_support import ATTEMPTS, Workshop, workshop

pytestmark = pytest.mark.postgres
__all__ = ["workshop"]

API = "/api/v1"


def used_lines(shown: dict[str, Any]) -> list[tuple[object, object, object]]:
    return [(line["spool_id"], line["channel"], line["grams"]) for line in shown["usage_lines"]]


# --- Accepting estimates --------------------------------------------------------------------------


@pytest.fixture
def from_unknown_slot(workshop: Workshop) -> UUID:
    """A black plate of 9 g from slot 1, which is Unknown, while Black C is in slot 3."""
    workshop.swap(1, None, "08:10")
    workshop.swap(3, "Black C", "08:10")
    workshop.model("Clip")
    plate = workshop.plate("Clip", "01", "9")

    return workshop.observed("Clip", 1, started="18:00", ended="18:30", plate_id=plate)


@pytest.fixture
def on_white(workshop: Workshop) -> UUID:
    workshop.model("Label")
    plate = workshop.plate("Label", "02", "5", colour="White")

    return workshop.observed("Label", 2, started="19:00", ended="19:30", plate_id=plate)


def test_the_spool_of_another_slot_is_no_guess_when_the_printer_named_the_slot(
    workshop: Workshop, from_unknown_slot: UUID, on_white: UUID
) -> None:
    assert workshop.to_confirm() == {str(from_unknown_slot): "spool_unknown", str(on_white): None}
    [line] = workshop.form(from_unknown_slot)["lines"]
    assert (line["spool"], line["channel"], line["suggested_g"]) == (None, 1, None)

    waiting = workshop.waiting()
    done = workshop.accept(*waiting["with_estimate"], *waiting["needs_number"])

    assert done["accepted"] == [str(on_white)]
    assert done["skipped"] == [{"attempt_id": str(from_unknown_slot), "reason": "spool_unknown"}]
    assert (workshop.net("Black C"), workshop.net("White")) == (176, 579)


def test_a_line_that_the_ledger_leaves_open_never_stops_the_other_prints(
    workshop: Workshop, on_white: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    clip = workshop.plate("Label", "03", "9")
    on_black = workshop.observed("Clip", 1, started="20:00", ended="20:30", plate_id=clip)
    confirm = completion.confirm
    unknown = UsageLine(None, 4, None, Provenance.MANUAL)

    def confirm_with_open_line(
        session: Session, actor: Any, attempt: Any, form: Any, *args: Any, **more: Any
    ) -> Any:
        if attempt.id == on_black:
            form = type(form)(result=form.result, lines=(*form.lines, unknown))

        return confirm(session, actor, attempt, form, *args, **more)

    monkeypatch.setattr("filamentry.printer.estimates.confirm", confirm_with_open_line)

    done = workshop.accept()

    assert done["accepted"] == [str(on_white), str(on_black)]
    assert (workshop.net("Black A"), workshop.net("White")) == (174, 579)
    assert workshop.to_confirm() == {str(on_black): "spool_unknown"}


# --- Logged by hand -------------------------------------------------------------------------------


def name_in_holder(workshop: Workshop, spool: str, since: str) -> None:
    with workshop.factory.begin() as session:
        change = SlotChange(
            workshop.slots_id,
            SlotKind.EXTERNAL,
            None,
            workshop.spools[spool],
            at(since),
            move=True,
        )
        spools.assign_slot(session, OWNER, change)


@pytest.fixture
def one_spool_printer(workshop: Workshop) -> Workshop:
    """Without slots. Its holder was Unknown until Black A was named in it at 18:15."""
    with workshop.factory.begin() as session:
        printer = session.get_one(Printer, workshop.printer_id)
        printer.capabilities = {
            **printer.capabilities,
            Capability.CHANNELS: CapabilitySupport.UNSUPPORTED,
        }

    # It never had slot 1, where the workshop has Black A.
    workshop.swap(1, None, "08:10")
    name_in_holder(workshop, "Black A", "18:15")

    return workshop


def log_desk_hook(workshop: Workshop, **body: Any) -> dict[str, Any]:
    return workshop.log(
        name="Desk hook",
        printer_id=str(workshop.printer_id),
        started_at="18:01",
        ended_at="18:40",
        **body,
    )


def spools_in(lines: list[dict[str, Any]]) -> list[str | None]:
    return [(line["spool"] or {}).get("label") for line in lines]


def test_a_print_logged_by_hand_gets_no_line_that_nobody_gave(one_spool_printer: Workshop) -> None:
    workshop = one_spool_printer
    draft = workshop.client.post(
        f"{ATTEMPTS}/draft-form",
        json={
            "result": "good",
            "name": "Desk hook",
            "printer_id": str(workshop.printer_id),
            "started_at": at("18:01").isoformat(),
            "ended_at": at("18:40").isoformat(),
        },
    ).json()
    assert spools_in(draft["lines"]) == ["Black A"]

    logged = log_desk_hook(workshop, lines=[workshop.line("Black A", "9", channel=None)])

    assert used_lines(logged) == [(str(workshop.spools["Black A"]), None, "9")]
    assert workshop.to_confirm() == {}

    corrected = workshop.confirm(
        logged["id"],
        lines=[workshop.line("Black A", "8", channel=None)],
        corrects=logged["settlement_number"],
    )
    assert used_lines(corrected) == [(str(workshop.spools["Black A"]), None, "8")]

    times = {"started_at": at("18:02").isoformat(), "ended_at": at("18:41").isoformat()}
    moved = workshop.confirm(logged["id"], times=times)
    assert used_lines(moved) == [(str(workshop.spools["Black A"]), None, "8")]


def test_a_print_logged_without_lines_keeps_the_unknown_spool_that_its_form_shows(
    one_spool_printer: Workshop,
) -> None:
    workshop = one_spool_printer
    logged = log_desk_hook(workshop)
    assert spools_in(workshop.form(logged["id"])["lines"]) == ["Black A", None]
    # 30 December: "A print logged by hand without a spool holds NO spool."
    assert not workshop.is_held_whole("Black C")

    black_a = workshop.line("Black A", "9", channel=None)
    saved = workshop.confirm(logged["id"], lines=[black_a])

    assert (None, None, None) in used_lines(saved)
    assert workshop.is_held_whole("Black C")

    # The form shows the open line now, so leaving it out again is no answer either.
    number = saved["settlement_number"]
    black_a["grams"] = "8"
    corrected = workshop.confirm(logged["id"], lines=[black_a], corrects=number)
    assert (None, None, None) in used_lines(corrected)
    assert workshop.is_held_whole("Black C")


# --- The form after an answer ---------------------------------------------------------------------


def test_the_form_asks_nothing_about_a_slot_that_has_its_spool(workshop: Workshop) -> None:
    workshop.swap(2, None, "08:10")
    label = workshop.observed("Label", 1, 2, started="18:01", ended="18:40")
    chosen = [workshop.line("Black A", "9"), workshop.line("Black C", "5", channel=2)]

    workshop.confirm(label, lines=chosen)

    assert workshop.to_confirm() == {}
    assert spools_in(workshop.form(label)["lines"]) == ["Black A", "Black C"]


def test_the_form_still_asks_about_the_other_unknown_slot(workshop: Workshop) -> None:
    workshop.swap(1, None, "08:10")
    workshop.swap(2, None, "08:10")
    label = workshop.observed("Label", 1, 2, started="18:01", ended="18:40")

    workshop.confirm(label, lines=[workshop.line("Black C", "9", channel=None)])

    assert sorted(spools_in(workshop.form(label)["lines"]), key=str) == ["Black C", None]
    assert workshop.to_confirm() == {str(label): "spool_unknown"}


# --- Everything that shows or changes such a print ------------------------------------------------


@pytest.fixture
def half_known(workshop: Workshop) -> dict[str, Any]:
    """From slots 1 and 2, with Black A in slot 1 and nobody who knows slot 2. Only the grams of
    Black A were given."""
    workshop.swap(2, None, "08:10")
    workshop.model("Label")
    plate = workshop.two_colour_plate("Label", "01")
    label = workshop.observed("Label", 1, 2, started="18:01", ended="18:40", plate_id=plate)

    return workshop.confirm(label, lines=[workshop.line("Black A", "9")])


def test_every_page_shows_a_print_with_an_open_line(
    workshop: Workshop, half_known: dict[str, Any]
) -> None:
    print_id, black_a = half_known["id"], workshop.spools["Black A"]
    assert used_lines(half_known) == [(str(black_a), 1, "9"), (None, 2, None)]
    assert workshop.to_confirm() == {print_id: "spool_unknown"}
    assert workshop.is_held_whole("White")

    lines = workshop.form(print_id)["lines"]
    assert [(line["spool"] or {}).get("label") for line in lines] == ["Black A", None]

    for path in (
        "/filament",
        *(f"/filament/spools/{spool_id}" for spool_id in workshop.spools.values()),
        *(f"/filament/spools/{spool_id}/history" for spool_id in workshop.spools.values()),
        f"/library/models/{workshop.models['Label']}",
        "/library/models",
        "/catalogue/models",
        f"/catalogue/facts?model_ids={workshop.models['Label']}",
        "/catalogue/slots",
        "/alerts",
        "/activity",
        "/printer/attempts",
    ):
        response = workshop.client.get(f"{API}{path}")
        assert response.status_code == 200, (path, response.text)


def test_an_open_line_survives_a_correction_and_its_undo(
    workshop: Workshop, half_known: dict[str, Any]
) -> None:
    print_id, black_a = half_known["id"], str(workshop.spools["Black A"])
    corrected = workshop.confirm(
        print_id,
        lines=[workshop.line("Black A", "8")],
        corrects=half_known["settlement_number"],
    )
    assert used_lines(corrected) == [(black_a, 1, "8"), (None, 2, None)]

    assert workshop.undo(corrected["undo_id"]).status_code == 200

    assert used_lines(workshop.get(print_id)) == [(black_a, 1, "9"), (None, 2, None)]
    assert workshop.net("Black A") == 174


def test_grams_move_to_another_spool_without_the_open_line(
    workshop: Workshop, half_known: dict[str, Any]
) -> None:
    print_id, number = UUID(half_known["id"]), half_known["settlement_number"]
    black_a, black_c = workshop.spools["Black A"], workshop.spools["Black C"]

    with workshop.factory.begin() as session:
        move = UsageMove(print_id, number, black_a, black_c)
        spools.move_usage(session, OWNER, [move], "move-key")

    workshop.read_usage_again(print_id)

    assert used_lines(workshop.get(print_id)) == [(str(black_c), 1, "9"), (None, 2, None)]
    assert (workshop.net("Black A"), workshop.net("Black C")) == (183, 167)


def test_the_first_answer_with_an_open_line_can_be_undone(
    workshop: Workshop, half_known: dict[str, Any]
) -> None:
    assert workshop.undo(half_known["undo_id"]).status_code == 200

    assert workshop.net("Black A") == 183
    assert workshop.get(half_known["id"])["usage_lines"] == []


def test_a_weighing_or_a_named_slot_leaves_the_open_line_to_the_owner(
    workshop: Workshop, half_known: dict[str, Any]
) -> None:
    print_id = half_known["id"]
    workshop.weigh("White", 575, "19:00")
    workshop.swap(2, "White", "19:10")
    workshop.read_usage_again(UUID(print_id))

    assert workshop.to_confirm() == {print_id: "spool_unknown"}
    assert not workshop.is_held_whole("White")

    answered = workshop.confirm(
        print_id,
        lines=[workshop.line("Black A", "9"), workshop.line("White", "5.9", channel=2)],
        corrects=workshop.get(print_id)["settlement_number"],
    )
    assert [line["grams"] for line in answered["usage_lines"]] == ["9", "5.9"]
    assert workshop.to_confirm() == {}

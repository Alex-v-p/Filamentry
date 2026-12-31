"""What an undo leaves behind: nothing that still counts, nothing lost, and nothing booked twice
(D6, rows 23 and 35, I366)."""

from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import select

from filamentry.library.models import PrintRecord
from filamentry.printer.models import Attempt
from filamentry.spools import service as spools
from filamentry.spools.contracts import SettledUsageLine
from tests.filament_scene import at
from tests.test_printer_results_support import ATTEMPTS, Workshop, workshop

pytestmark = pytest.mark.postgres
__all__ = ["workshop"]


def times(started: str, ended: str) -> dict[str, str]:
    return {"started_at": at(started).isoformat(), "ended_at": at(ended).isoformat()}


def refused_because(answer: Any) -> tuple[str, str]:
    refusal = answer.json()

    return refusal["code"], refusal["context"]["reason"]


# --- Undo of logging ------------------------------------------------------------------------------


def log_clip_of_the_library(workshop: Workshop, **body: Any) -> dict[str, Any]:
    workshop.model("Clip")
    plate = workshop.plate("Clip", "02", None)

    return workshop.log(
        plate_id=str(plate),
        started_at="19:00",
        ended_at="19:30",
        contents=[
            {
                "revision_id": str(workshop.revisions["Clip"]),
                "good": 1,
                "failed": 0,
                "fit": "fit_confirmed",
            }
        ],
        lines=[workshop.line("Black A", "6")],
        **body,
    )


def test_undo_of_logging_takes_the_pieces_and_the_fit_back(workshop: Workshop) -> None:
    logged = log_clip_of_the_library(workshop)
    assert (workshop.good_pieces("Clip"), workshop.fit_of("Clip")) == (1, "fit_confirmed")

    assert workshop.undo(logged["undo_id"]).status_code == 200

    assert workshop.net("Black A") == 183
    assert (workshop.good_pieces("Clip"), workshop.fit_of("Clip")) == (0, "untested")


@pytest.mark.parametrize("run", [None, "Plate 01"])
def test_a_print_of_which_logging_was_undone_can_be_put_back(
    workshop: Workshop, run: str | None
) -> None:
    planned = {} if run is None else {"planned_run_id": str(workshop.runs[run])}
    logged = log_clip_of_the_library(workshop, **planned)
    before = workshop.free("Black A")
    workshop.undo(logged["undo_id"])
    assert workshop.reserved("Black A") == 174

    back = workshop.send(logged["id"], "put-back").json()

    assert workshop.free("Black A") == before
    assert (back["owner_result"], back["usage_confirmed"]) == ("good", True)
    assert back["planned_run_id"] == planned.get("planned_run_id")
    assert (workshop.good_pieces("Clip"), workshop.fit_of("Clip")) == (1, "fit_confirmed")
    assert workshop.to_confirm() == {}


def test_undo_of_logging_history_from_before_the_app(workshop: Workshop) -> None:
    workshop.model("Clip")
    logged = workshop.client.post(
        ATTEMPTS,
        json={
            "imported": True,
            "status": "finished",
            "revision_id": str(workshop.revisions["Clip"]),
        },
    ).json()
    assert prints_of(workshop, "Clip") == 1

    workshop.undo(logged["undo_id"])
    assert prints_of(workshop, "Clip") == 0

    workshop.send(logged["id"], "put-back")
    assert prints_of(workshop, "Clip") == 1


def prints_of(workshop: Workshop, model: str) -> int:
    """How many prints the library knows of the one revision of this model."""
    with workshop.factory() as session:
        found = session.scalars(
            select(PrintRecord).where(PrintRecord.revision_id == workshop.revisions[model])
        ).all()

    return len(found)


# --- Another print is counted by now --------------------------------------------------------------


def test_undo_of_new_times_never_books_beside_the_same_print(workshop: Workshop) -> None:
    """Counted twice, Black A would be at 175 g."""
    logged = workshop.log(
        name="Test clip",
        started_at="19:00",
        ended_at="19:35",
        lines=[workshop.line("Black A", "4")],
    )
    observed = workshop.observed("Test clip", started="19:00", ended="19:30")
    moved = workshop.send(logged["id"], "confirm", times=times("20:00", "20:30")).json()
    workshop.confirm(observed, lines=[workshop.line("Black A", "4")])
    assert workshop.net("Black A") == 175
    before = workshop.everything()

    refused = workshop.undo(moved["undo_id"])

    assert refused_because(refused) == ("cannot_be_undone", "changed_since")
    assert workshop.everything() == before


def test_undo_of_a_merge_never_books_beside_a_third_record(workshop: Workshop) -> None:
    observed = workshop.observed("Test clip", started="19:00", ended="19:30")
    workshop.confirm(observed, lines=[workshop.line("Black A", "4")])
    clip: dict[str, Any] = {
        "started_at": "19:00",
        "ended_at": "19:35",
        "lines": [workshop.line("Black A", "4")],
    }
    logged = workshop.log(name="Clip", **clip)
    merged = workshop.merge(observed, logged["id"], keep_result=str(observed))
    third = workshop.log(name="Clip again", **clip)
    assert (workshop.net("Black A"), third["waiting_because"]) == (179, None)
    before = workshop.everything()

    refused = workshop.undo(merged["undo_id"])

    assert refused_because(refused) == ("cannot_be_undone", "changed_since")
    assert workshop.everything() == before


# --- Exactly as it was ----------------------------------------------------------------------------


def test_undo_of_a_correction_keeps_the_note_about_colour_change_waste(
    workshop: Workshop,
) -> None:
    workshop.model("Label")
    plate = workshop.two_colour_plate("Label", "01")
    label = workshop.observed("Label", 1, 2, started="19:00", ended="20:00", plate_id=plate)
    workshop.leave_out_waste(label)
    estimate = [
        workshop.line("Black A", "2.1", provenance="slicer"),
        workshop.line("White", "5.9", provenance="slicer", channel=2),
    ]
    first = workshop.confirm(label, lines=estimate)
    before = [free_without_moments(workshop, one) for one in ("Black A", "White")]
    assert [line.waste_missing for line in ledger_lines(workshop, label)] == [True, True]
    second = workshop.confirm(
        label,
        lines=[workshop.line("Black A", "3"), workshop.line("White", "7", channel=2)],
        corrects=first["settlement_number"],
    )

    assert workshop.undo(second["undo_id"]).status_code == 200

    assert [line.waste_missing for line in ledger_lines(workshop, label)] == [True, True]
    assert [free_without_moments(workshop, one) for one in ("Black A", "White")] == before


def test_undo_of_a_correction_still_asks_about_a_slot_set_to_unknown_since(
    workshop: Workshop,
) -> None:
    """The slot became unknown during the print, so its unknown spool waits for an answer before
    the correction, after it and after the undo (D6, routes 37 and 44)."""
    clip = workshop.observed("Test clip", started="18:01", ended="18:40")
    first = workshop.confirm(clip, lines=[workshop.line("Black A", "9")])
    workshop.swap(1, None, "18:20")
    workshop.read_usage_again(clip)
    assert workshop.to_confirm() == {str(clip): "spool_unknown"}
    assert workshop.is_held_whole("Black C")
    second = workshop.confirm(
        clip, lines=[workshop.line("Black A", "8")], corrects=first["settlement_number"]
    )
    assert [line.grams for line in ledger_lines(workshop, clip)] == [8, None]

    assert workshop.undo(second["undo_id"]).status_code == 200

    assert [line.grams for line in ledger_lines(workshop, clip)] == [9]
    assert workshop.to_confirm() == {str(clip): "spool_unknown"}
    assert workshop.is_held_whole("Black C")


def free_without_moments(workshop: Workshop, spool: str) -> tuple[object, ...]:
    free = workshop.free(spool)

    return free.net_g, free.new_plates_g, free.amount_misses_waste


def ledger_lines(workshop: Workshop, attempt_id: UUID) -> tuple[SettledUsageLine, ...]:
    with workshop.factory() as session:
        return tuple(spools.attempt_usage(session, attempt_id).lines)


def test_undo_of_a_link_never_moves_a_print_logged_by_hand(workshop: Workshop) -> None:
    """That undo has no time limit, and the times are the owner's own."""
    workshop.model("Tests")
    plate = workshop.plate("Tests", "01", "21.54")
    logged = workshop.client.post(
        ATTEMPTS, json={"name": "Clip", "status": "finished", **times("19:00", "19:35")}
    ).json()
    linked = workshop.link(UUID(logged["id"]), plate)
    workshop.send(logged["id"], "confirm", times=times("20:00", "20:30"))

    refused = workshop.undo(linked["undo_id"])

    assert refused_because(refused) == ("cannot_be_undone", "changed_since")

    with workshop.factory() as session:
        [kept] = session.scalars(select(Attempt))
        assert (kept.started_at, kept.ended_by) == (at("20:00"), at("20:30"))


# --- Undo of unlinking ----------------------------------------------------------------------------


def partly_good_print(workshop: Workshop) -> tuple[UUID, UUID]:
    """The print and its plate with two parts, of which the owner said that one came out good."""
    workshop.model("Tests", "Clip", "Sleeve")
    plate = workshop.plate("Tests", "01", "21.54", "Clip", "Sleeve")
    printed = workshop.observed("Tests 01", started="19:45", ended="21:54", plate_id=plate)
    counts = [
        {"revision_id": str(workshop.revisions["Clip"]), "good": 1, "failed": 0},
        {"revision_id": str(workshop.revisions["Sleeve"]), "good": 0, "failed": 1},
    ]
    workshop.confirm(
        printed, "partly_good", contents=counts, lines=[workshop.line("Black A", "21.54")]
    )

    return printed, plate


def counts_of(workshop: Workshop, attempt_id: UUID) -> dict[str, tuple[int | None, int | None]]:
    names = {str(revision): name for name, revision in workshop.revisions.items()}

    return {
        names[one["revision_id"]]: (one["good"], one["failed"])
        for one in workshop.get(attempt_id)["contents"]
    }


def test_undo_of_unlinking_brings_the_typed_counts_back(workshop: Workshop) -> None:
    """D6, "Partly good": only the owner can say which part it was."""
    printed, _ = partly_good_print(workshop)
    unlinked = workshop.unlink(printed)
    assert counts_of(workshop, printed) == {}

    assert workshop.undo(unlinked["undo_id"]).status_code == 200

    assert counts_of(workshop, printed) == {"Clip": (1, 0), "Sleeve": (0, 1)}
    assert workshop.good_pieces("Tests") == 1


def test_the_typed_counts_come_back_after_linking_once_more(workshop: Workshop) -> None:
    """D6: linking it asks "What came out?" again. Both undone, the answer is there."""
    printed, plate = partly_good_print(workshop)
    unlinked = workshop.unlink(printed)
    linked = workshop.link(printed, plate)
    assert counts_of(workshop, printed) == {"Clip": (None, None), "Sleeve": (None, None)}

    assert workshop.undo(linked["undo_id"]).status_code == 200
    assert workshop.undo(unlinked["undo_id"]).status_code == 200

    assert counts_of(workshop, printed) == {"Clip": (1, 0), "Sleeve": (0, 1)}
    assert workshop.good_pieces("Tests") == 1

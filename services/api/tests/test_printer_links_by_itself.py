"""The one link that the app may make without asking, for the planner; and the slots of a print."""

from uuid import UUID

import pytest

from filamentry.printer import service as printer
from filamentry.printer import used_slots
from filamentry.printer.models import AttemptSlot, Job
from filamentry.spools import service as spools
from tests.filament_scene import at
from tests.test_printer_results_support import Workshop, workshop

pytestmark = pytest.mark.postgres
__all__ = ["workshop"]


def _link(workshop: Workshop, attempt_id: UUID, plate_id: UUID) -> bool:
    with workshop.factory.begin() as session:
        return printer.link_by_itself(session, attempt_id, plate_id, workshop.runs["Plate 01"])


def test_the_next_planned_plate_is_linked_once(workshop: Workshop) -> None:
    workshop.model("Tests")
    plate = workshop.plate("Tests", "01", "21.54")
    printed = workshop.observed("plate_01.gcode", started="19:45")

    assert _link(workshop, printed, plate)
    assert not _link(workshop, printed, plate)

    linked = workshop.get(printed)
    assert (linked["plate_id"], linked["match"]["confirmed_by"]) == (str(plate), "app")
    assert linked["planned_run_id"] == str(workshop.runs["Plate 01"])

    # A second print of the same file is only proposed.
    workshop.end(printed, "21:54")
    again = workshop.observed("plate_01.gcode again", started="22:00")
    assert not _link(workshop, again, plate)


def test_what_the_owner_answered_is_never_linked_over(workshop: Workshop) -> None:
    workshop.model("Tests")
    plate = workshop.plate("Tests", "01", "21.54")
    printed = workshop.observed("plate_01.gcode", started="19:45")
    workshop.send(printed, "match", method="PUT", not_in_library=True)

    assert not _link(workshop, printed, plate)


def test_the_slots_that_were_seen_one_by_one_name_the_spools_once_the_print_ended(
    workshop: Workshop,
) -> None:
    """A printer that only says which slot is active now."""
    workshop.model("Tests")
    plate = workshop.plate("Tests", "01", "21.54")
    printed = workshop.observed("Plate 01", started="19:45", plate_id=plate)

    with workshop.factory.begin() as session:
        for job in session.query(Job):
            job.channels = None

        for clock in ("19:46", "19:50", "19:48"):
            used_slots.note(session, printed, [1], at(clock))

        slot = session.get_one(AttemptSlot, (printed, 1))
        assert (slot.first_seen_at, slot.last_seen_at) == (at("19:46"), at("19:50"))

    # There can be more slots while it still prints, so any black spool may be the one.
    with workshop.factory.begin() as session:
        printer.report_open_prints(session)
        assert spools.spools_of_print(session, printed)[0].spool_id is None

    workshop.end(printed, "21:54")
    [line] = workshop.form(printed)["lines"]
    assert (line["spool"]["label"], line["suggested_g"]) == ("Black A", "21.54")

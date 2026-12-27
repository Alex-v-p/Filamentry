"""A slot change is undone while a print is merged into another record; then the merge is undone.

Black C is in slot 1 since 17:00 and Black A since 17:30. The printer reports Clip from slot 1,
18:01 to 18:40, confirmed with 9 g on Black A. Black A had 183 g. Black C has 176 g with 162 g
reserved, so 14 g is free. Clip is booked again as it was, and then it asks for Black C as when it
had never been merged (D4, criterion 61).
"""

from collections.abc import Sequence
from uuid import UUID

import pytest

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER, ActivityFilter
from filamentry.filament import service as filament
from tests.test_printer_results_support import Workshop, workshop

pytestmark = pytest.mark.postgres
__all__ = ["workshop"]


class Case:
    def __init__(self, workshop: Workshop) -> None:
        self.workshop = workshop
        self.set_slot("Black C", "17:00")
        self.black_a_in = self.set_slot("Black A", "17:30")
        self.print_id = str(workshop.observed("Clip", started="18:01", ended="18:40"))
        self.other_id = ""

    def set_slot(self, spool: str | None, since: str) -> UUID:
        """Returns the entry, to undo it."""
        self.workshop.swap(1, spool, since)

        with self.workshop.factory() as session:
            wanted = ActivityFilter(actions=("slot.assigned", "slot.cleared"))
            [entry], _ = activity.list_events(session, wanted, limit=1)

        return entry.id

    def confirm(self, **grams: str | None) -> None:
        number = self.workshop.get(self.print_id)["settlement_number"]
        names = {"a": "Black A", "c": "Black C"}
        lines = [self.workshop.line(names[key], used) for key, used in grams.items()]
        self.workshop.confirm(self.print_id, lines=lines, corrects=number or None)

    def merge(self) -> str:
        """With a record of the same print that was logged by hand, on a spool that stays out of all
        this. Returns what undoes it."""
        if not self.other_id:
            logged = self.workshop.log(
                name="Clip",
                started_at="18:02",
                ended_at="18:39",
                lines=[self.workshop.line("White", "4", channel=None)],
            )
            self.other_id = logged["id"]

        merged = self.workshop.merge(self.other_id, self.print_id, keep_result=self.print_id)
        undo_id: str = merged["undo_id"]

        return undo_id

    def undo_merge(self, undo_id: str) -> None:
        response = self.workshop.undo(undo_id)
        assert response.status_code == 200, response.text

    def undo(self, *event_ids: UUID) -> Sequence[UUID]:
        with self.workshop.factory.begin() as session:
            return filament.undo(session, OWNER, event_ids).event_ids

    def lines(self) -> dict[str, str | None]:
        names = {str(spool_id): name for name, spool_id in self.workshop.spools.items()}
        used = self.workshop.get(self.print_id)["usage_lines"]

        return {names[line["spool_id"]]: line["grams"] for line in used}

    def is_listed(self) -> bool:
        return self.print_id in self.workshop.to_confirm()

    def is_open(self) -> bool:
        """Black C is held whole and the print asks for it."""
        free = self.workshop.new_plates("Black C") == [0]
        assert free == self.is_listed()

        return free


@pytest.fixture
def case(workshop: Workshop) -> Case:
    return Case(workshop)


def test_the_spool_that_turned_out_to_be_there_joins(case: Case) -> None:
    case.confirm(a="9")
    assert case.workshop.new_plates("Black C") == [14]
    merged = case.merge()
    undone = case.undo(case.black_a_in)

    case.undo_merge(merged)

    assert case.is_open()
    assert case.workshop.net("Black A") == 174

    # As after any undo: it goes again, and it comes back.
    put_back = case.undo(*undone)
    assert case.workshop.new_plates("Black C") == [14]
    assert not case.is_listed()
    case.undo(*put_back)
    assert case.is_open()

    case.confirm(a="0", c="9")
    assert (case.workshop.net("Black A"), case.workshop.net("Black C")) == (183, 167)
    assert not case.is_listed()


def test_a_spool_that_already_had_its_answer_is_not_asked_again(case: Case) -> None:
    case.confirm(a="9", c="0")
    merged = case.merge()
    case.undo(case.black_a_in)

    case.undo_merge(merged)

    assert case.workshop.new_plates("Black C") == [14]
    assert not case.is_listed()


def test_an_undo_that_is_undone_before_the_merge_is_asks_nothing(case: Case) -> None:
    case.confirm(a="9")
    merged = case.merge()
    case.undo(*case.undo(case.black_a_in))

    case.undo_merge(merged)

    assert case.workshop.new_plates("Black C") == [14]
    assert not case.is_listed()


def test_a_change_from_after_the_merge_that_is_undone_asks_nothing(case: Case) -> None:
    """Another spool, entered and undone while the print was merged: all is as it was."""
    case.confirm(c="9")
    merged = case.merge()
    white_in = case.set_slot("White", "17:40")
    case.undo(white_in)

    case.undo_merge(merged)

    assert case.lines() == {"Black C": "9"}
    assert not case.is_listed()

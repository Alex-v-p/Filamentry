"""A slot is changed while a print is merged into another record; then the merge is undone.

Black C is in slot 1 since 17:00 and Black A since 17:30. The printer reports Clip from slot 1,
18:01 to 18:40, confirmed with 9 g on Black A. Black A had 183 g. Black C has 176 g with 162 g
reserved, so 14 g is free. Clip is booked again as it was, and then it asks for Black C as when it
had never been merged (D4, criterion 61).

The same when a change is entered or corrected in between, and for a print logged by hand (D4,
criterion 63).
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
    def __init__(
        self,
        workshop: Workshop,
        *,
        is_by_hand: bool = False,
        in_slot: Sequence[str] = ("Black C", "Black A"),
    ) -> None:
        self.workshop = workshop
        self.is_by_hand = is_by_hand

        for spool, since in (("Black C", "17:00"), ("Black A", "17:30")):
            if spool in in_slot:
                self.black_a_in = self.set_slot(spool, since)

        self.print_id = (
            "" if is_by_hand else str(workshop.observed("Clip", started="18:01", ended="18:40"))
        )
        self.other_id = ""

    def set_slot(self, spool: str | None, since: str) -> UUID:
        """Returns the entry, to undo it."""
        self.workshop.swap(1, spool, since)

        with self.workshop.factory() as session:
            wanted = ActivityFilter(actions=("slot.assigned", "slot.cleared"))
            [entry], _ = activity.list_events(session, wanted, limit=1)

        return entry.id

    def confirm(self, **grams: str | None) -> None:
        names = {"a": "Black A", "c": "Black C"}
        lines = [self.workshop.line(names[key], used) for key, used in grams.items()]

        # One that is logged by hand is confirmed when it is logged.
        if not self.print_id:
            logged = self.workshop.log(
                name="Clip",
                printer_id=str(self.workshop.printer_id),
                started_at="18:01",
                ended_at="18:40",
                lines=lines,
            )
            self.print_id = logged["id"]
            return

        number = self.workshop.get(self.print_id)["settlement_number"]
        self.workshop.confirm(self.print_id, lines=lines, corrects=number or None)

    def merge(self) -> str:
        """With another record of the same print, on a spool that stays out of all this: one was
        logged by hand and the printer reported the other. Returns what undoes it."""
        if not self.other_id and self.is_by_hand:
            reported = self.workshop.observed("Clip", 2, started="18:02", ended="18:39")
            self.other_id = str(reported)
        elif not self.other_id:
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


# --- Entered or corrected in between (criterion 63) -----------------------------------------------


BY_HAND = pytest.mark.parametrize("is_by_hand", [False, True], ids=["reported", "by hand"])
# "Since when" of Black A turns out to be after the print, or Black C was put in before it.
CHANGES = pytest.mark.parametrize("change", ["corrected", "entered"])


def changed_while_merged(workshop: Workshop, change: str, *, is_by_hand: bool) -> tuple[Case, UUID]:
    """After the undo of the merge. Also the entry of the slot change."""
    in_slot = ("Black C", "Black A") if change == "corrected" else ("Black A",)
    case = Case(workshop, is_by_hand=is_by_hand, in_slot=in_slot)
    case.confirm(a="9")
    assert (workshop.net("Black A"), workshop.new_plates("Black C")) == (174, [14])
    merged = case.merge()

    if change == "corrected":
        entry = case.set_slot("Black A", "19:00")
    else:
        entry = case.set_slot("Black C", "17:45")

    case.undo_merge(merged)

    return case, entry


@CHANGES
@BY_HAND
def test_c63_a_change_in_between_lets_the_other_spool_join(
    workshop: Workshop, change: str, *, is_by_hand: bool
) -> None:
    case, _ = changed_while_merged(workshop, change, is_by_hand=is_by_hand)

    assert case.is_open()
    assert case.lines() == {"Black A": "9", "Black C": None}
    assert workshop.net("Black A") == 174

    case.confirm(a="0", c="9")
    assert (workshop.net("Black A"), workshop.net("Black C")) == (183, 167)
    assert not case.is_listed()


@CHANGES
@BY_HAND
def test_c63_the_spool_goes_again_with_the_change(
    workshop: Workshop, change: str, *, is_by_hand: bool
) -> None:
    case, entry = changed_while_merged(workshop, change, is_by_hand=is_by_hand)

    # Undone and put back, twice.
    for _ in range(2):
        [undone] = case.undo(entry)
        assert workshop.new_plates("Black C") == [14]
        assert case.lines() == {"Black A": "9"}
        assert not case.is_listed()

        [entry] = case.undo(undone)
        assert case.is_open()
        assert case.lines() == {"Black A": "9", "Black C": None}

    assert workshop.net("Black A") == 174


@BY_HAND
def test_grams_that_were_confirmed_stay_when_the_change_is_undone(
    workshop: Workshop, *, is_by_hand: bool
) -> None:
    case, entry = changed_while_merged(workshop, "corrected", is_by_hand=is_by_hand)
    case.confirm(a="0", c="9")

    case.undo(entry)

    assert case.lines() == {"Black A": "0", "Black C": "9"}
    assert workshop.net("Black C") == 167


@BY_HAND
def test_an_answer_from_before_the_merge_is_not_asked_again(
    workshop: Workshop, *, is_by_hand: bool
) -> None:
    case = Case(workshop, is_by_hand=is_by_hand)
    case.confirm(a="9", c="0")
    merged = case.merge()
    case.set_slot("Black A", "19:00")

    case.undo_merge(merged)

    assert workshop.new_plates("Black C") == [14]
    assert not case.is_listed()


@BY_HAND
def test_changes_that_cancel_each_other_out_ask_nothing(
    workshop: Workshop, *, is_by_hand: bool
) -> None:
    """Only the slots from before the merge count, not those between two changes."""
    case = Case(workshop, is_by_hand=is_by_hand)
    case.confirm(c="9")
    merged = case.merge()
    case.set_slot("Black A", "19:00")
    case.set_slot("Black A", "17:30")

    case.undo_merge(merged)

    assert case.lines() == {"Black C": "9"}
    assert not case.is_listed()


@BY_HAND
def test_a_second_correction_that_is_undone_leaves_the_spool_in(
    workshop: Workshop, *, is_by_hand: bool
) -> None:
    """Black C was there for the whole print since the first one already."""
    case = Case(workshop, is_by_hand=is_by_hand)
    case.confirm(a="9")
    merged = case.merge()
    first = case.set_slot("Black A", "19:00")
    second = case.set_slot("Black A", "19:30")
    case.undo_merge(merged)
    assert case.is_open()

    case.undo(second)
    assert case.is_open()

    case.undo(first)
    assert workshop.new_plates("Black C") == [14]
    assert not case.is_listed()


def test_a_print_by_hand_on_a_spool_in_no_slot_stays_the_answer(workshop: Workshop) -> None:
    """D4, criterion 62: nothing says which slot it used."""
    # Black A is in slot 1 since the morning, until nobody knows what is.
    workshop.swap(1, None, "17:00")
    case = Case(workshop, is_by_hand=True, in_slot=())
    case.confirm(a="9")
    merged = case.merge()
    case.set_slot("Black C", "17:30")

    case.undo_merge(merged)

    assert case.lines() == {"Black A": "9"}
    assert workshop.new_plates("Black C") == [14]
    assert not case.is_listed()

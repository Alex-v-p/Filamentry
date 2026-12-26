"""A swap during a print that the owner logged by hand: before or after saving makes the difference.

What the slots said when the owner named the spool is known by then, so that spool is the answer and
nothing else is held (D6, "Which lines"). A swap that is entered afterwards is news: the new spool
is held from the swap, and the print asks for its grams (D6, routes 37 and 44).

The print runs from 18:01 to 18:40. Black A is on the line. Black C has 14 g that isn't reserved.
"""

from collections.abc import Sequence
from typing import Any
from uuid import UUID

import pytest

from filamentry.activity.contracts import OWNER
from filamentry.printer import filament_use
from filamentry.spools import service as spools
from filamentry.spools.contracts import SlotChange, SlotKind
from tests.filament_scene import at
from tests.test_printer_results_support import Workshop, workshop

pytestmark = pytest.mark.postgres
__all__ = ["workshop"]

NOTHING = "nothing"


class Case:
    def __init__(self, workshop: Workshop) -> None:
        self.workshop = workshop
        self.print_id = ""

    # --- The slots ---

    def fill(self, content: str) -> None:
        """What is in slot 1 before the print."""
        if content != "Black A":
            self.set_slot(1, content, "17:00")

    def set_slot(self, slot: int, content: str, since: str) -> None:
        if content == "empty":
            with self.workshop.factory.begin() as session:
                change = SlotChange(
                    self.workshop.printer_id, SlotKind.FEEDER, slot, None, at(since)
                )
                spools.assign_slot(session, OWNER, change)
        else:
            self.workshop.swap(slot, None if content == "unknown" else content, since)

        self.workshop.read_usage_again(*([UUID(self.print_id)] if self.print_id else []))

    def swap(self, contents: Sequence[str]) -> None:
        for number, content in enumerate(contents):
            self.set_slot(1, content, f"18:{10 + 10 * number}")

    # --- The print ---

    def log_running(self, line: str) -> None:
        self._log(result=None, status="started", started_at="18:01", **self._lines(line, None))

    def log_ended(self, line: str) -> None:
        self._log(started_at="18:01", ended_at="18:40", **self._lines(line, "9"))

    def _log(self, **body: Any) -> None:
        printer_id = str(self.workshop.printer_id)
        self.print_id = self.workshop.log(name="Clip", printer_id=printer_id, **body)["id"]

    def _lines(self, spool: str, grams: str | None) -> dict[str, Any]:
        if spool == NOTHING:
            return {}

        name = None if spool == "unknown" else spool

        return {"lines": [self.workshop.line(name, grams, channel=None)]}

    def finish(self) -> None:
        """ "Enter grams", with those of Black A alone."""
        times = {"started_at": at("18:01").isoformat(), "ended_at": at("18:40").isoformat()}
        lines = self._lines("Black A", "9")
        self.workshop.confirm(self.print_id, times=times, **lines)

    def a_minute_later(self) -> None:
        filament_use.report_every_minute(self.workshop.factory)

    # --- What it says ---

    def asks_about(self) -> set[str | None]:
        lines = self.workshop.form(self.print_id)["lines"]

        return {(line["spool"] or {}).get("label") for line in lines}

    def check(self, *, is_held: bool) -> None:
        """Black C, in the ledger, the form and the list: they always say the same."""
        for _ in range(2):
            assert self.workshop.new_plates("Black C") == [0 if is_held else 14]
            assert ("Black C" in self.asks_about()) == is_held
            assert (self.print_id in self.workshop.to_confirm()) == is_held
            self.a_minute_later()


@pytest.fixture
def case(workshop: Workshop) -> Case:
    return Case(workshop)


# What is in slot 1 before the print, and what goes in it during the print.
SWAPS = [
    ("Black A", ["Black C"]),
    ("unknown", ["Black C"]),
    ("unknown", ["Black A", "Black C"]),
    ("empty", ["Black C"]),
    ("empty", ["Black A", "Black C"]),
    ("White", ["Black C"]),
    ("White", ["Black A", "Black C"]),
]
IDS = [f"{before}, {', '.join(during)}" for before, during in SWAPS]


@pytest.mark.parametrize(("before", "during"), SWAPS, ids=IDS)
@pytest.mark.parametrize("line", ["Black A", "unknown", NOTHING])
def test_a_swap_while_it_is_still_printing_holds_the_other_spool(
    case: Case, before: str, during: list[str], line: str
) -> None:
    case.fill(before)
    case.log_running(line)

    case.swap(during)

    assert case.workshop.new_plates("Black C") == [0]
    case.a_minute_later()
    assert case.workshop.new_plates("Black C") == [0]

    if line == "Black A":
        assert "Black C" in case.asks_about()

        # Leaving it out of the form is no answer.
        case.finish()
        case.check(is_held=True)


@pytest.mark.parametrize(("before", "during"), SWAPS, ids=IDS)
def test_a_swap_after_confirming_holds_the_other_spool(
    case: Case, before: str, during: list[str]
) -> None:
    case.fill(before)
    case.log_ended("Black A")
    assert case.workshop.new_plates("Black C") == [14]

    case.swap(during)

    case.check(is_held=True)


@pytest.mark.parametrize(("before", "during"), SWAPS, ids=IDS)
@pytest.mark.parametrize("line", ["ended", "Black A", "unknown", NOTHING])
def test_the_spool_on_the_line_is_the_answer_for_a_swap_that_was_known(
    case: Case, before: str, during: list[str], line: str
) -> None:
    """``line``: how it was logged. Of a print that still runs, the spool is only named when it is
    finished, unless it was given before the swap was known."""
    case.fill(before)

    if line == "ended":
        case.swap(during)
        case.log_ended("Black A")
    elif line == "Black A":
        case.swap(during)
        case.log_running(line)
        assert case.workshop.new_plates("Black C") == [14]
        case.finish()
    else:
        case.log_running(line)
        case.swap(during)
        case.finish()

    case.check(is_held=False)


@pytest.mark.parametrize("is_known", [True, False], ids=["known", "entered later"])
def test_taking_it_back_and_booking_it_again_changes_nothing(case: Case, *, is_known: bool) -> None:
    """D6, route 34: a line that was open is held again, and nothing else is."""
    if is_known:
        case.swap(["Black C"])

    case.log_ended("Black A")

    if not is_known:
        case.swap(["Black C"])

    is_held = not is_known
    case.check(is_held=is_held)

    workshop = case.workshop
    removed = workshop.send(case.print_id, "remove").json()
    assert workshop.new_plates("Black C") == [14]
    assert workshop.undo(removed["undo_id"]).status_code == 200
    case.check(is_held=is_held)

    lines = [workshop.line("Black A", "8", channel=None)]
    number = workshop.get(case.print_id)["settlement_number"]
    changed = workshop.confirm(case.print_id, lines=lines, corrects=number)
    case.check(is_held=is_held)
    assert workshop.undo(changed["undo_id"]).status_code == 200
    case.check(is_held=is_held)

    times = {"started_at": at("18:02").isoformat(), "ended_at": at("18:41").isoformat()}
    assert workshop.send(case.print_id, "confirm", times=times).status_code == 200
    case.check(is_held=is_held)


def test_zero_grams_answers_a_swap_that_was_entered_later(case: Case) -> None:
    case.log_ended("Black A")
    case.swap(["Black C"])
    workshop = case.workshop

    workshop.confirm(
        case.print_id,
        lines=[
            workshop.line("Black A", "9", channel=None),
            workshop.line("Black C", "0", channel=1),
        ],
        corrects=workshop.get(case.print_id)["settlement_number"],
    )

    assert workshop.new_plates("Black C") == [14]
    assert workshop.to_confirm() == {}


@pytest.mark.parametrize("before", ["Black A", "unknown"])
def test_a_slot_that_the_print_does_not_use_holds_nothing(case: Case, before: str) -> None:
    """Black A is named in slot 1 during the print, so that is the slot it prints from."""
    case.fill(before)
    case.log_running("Black A")

    if before == "unknown":
        case.set_slot(1, "Black A", "18:10")

    case.set_slot(3, "Black C", "18:20")

    assert case.workshop.new_plates("Black C") == [14]
    case.a_minute_later()
    assert case.workshop.new_plates("Black C") == [14]


@pytest.mark.parametrize("is_known", [True, False], ids=["known", "entered later"])
@pytest.mark.parametrize("before", ["Black A", "White"])
def test_a_slot_that_becomes_unknown_brings_an_unknown_spool(
    case: Case, before: str, *, is_known: bool
) -> None:
    """D6, route 37 names it beside a swap."""
    case.fill(before)

    if is_known:
        case.swap(["unknown"])

    case.log_running("Black A")

    if not is_known:
        case.swap(["unknown"])

    assert case.workshop.new_plates("Black C") == [14 if is_known else 0]
    assert (None in case.asks_about()) == (not is_known)
    case.finish()
    assert case.workshop.new_plates("Black C") == [14 if is_known else 0]
    assert (case.print_id in case.workshop.to_confirm()) == (not is_known)


def test_a_swap_counts_from_the_logging_when_nobody_knows_the_start(case: Case) -> None:
    """It was certainly printing when the owner logged it as such."""
    workshop = case.workshop
    case.print_id = workshop.log(
        result=None,
        name="Clip",
        status="started",
        printer_id=str(workshop.printer_id),
        lines=[workshop.line("Black A", None, channel=None)],
    )["id"]
    assert workshop.new_plates("Black C") == [14]

    with workshop.factory.begin() as session:
        change = SlotChange(
            workshop.printer_id, SlotKind.FEEDER, 1, workshop.spools["Black C"], None, move=True
        )
        spools.assign_slot(session, OWNER, change)

    assert workshop.new_plates("Black C") == [0]
    assert "Black C" in case.asks_about()

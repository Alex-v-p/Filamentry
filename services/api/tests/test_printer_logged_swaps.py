"""A swap during a print that the owner logged by hand: before or after saving makes the difference.

What the slots said when the owner named the spool is known by then, so that spool is the answer and
nothing else is held (D6, "Which lines"). A swap that is entered afterwards is news: the new spool
is held from the swap, and the print asks for its grams (D6, routes 37 and 44). That goes for the
same spool that is put in again, and for a print that was logged without a spool too.

The print runs from 18:01 to 18:40. Black A is on the line. Black C has 14 g that isn't reserved.
"""

from collections.abc import Sequence
from typing import Any
from uuid import UUID

import pytest

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER, ActivityFilter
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
                change = SlotChange(self.workshop.slots_id, SlotKind.FEEDER, slot, None, at(since))
                spools.assign_slot(session, OWNER, change)
        else:
            self.workshop.swap(slot, None if content == "unknown" else content, since)

        self.workshop.read_usage_again(*([UUID(self.print_id)] if self.print_id else []))

    def swap(self, contents: Sequence[str]) -> None:
        for number, content in enumerate(contents):
            self.set_slot(1, content, f"18:{10 + 10 * number}")

    # --- The print ---

    def log_running(self, *names: str) -> None:
        self._log(result=None, status="started", started_at="18:01", **self._lines(names, None))

    def log_ended(self, *names: str) -> None:
        self._log(started_at="18:01", ended_at="18:40", **self._lines(names, "9"))

    def _log(self, **body: Any) -> None:
        printer_id = str(self.workshop.printer_id)
        self.print_id = self.workshop.log(name="Clip", printer_id=printer_id, **body)["id"]

    def _lines(self, names: Sequence[str], grams: str | None) -> dict[str, Any]:
        if NOTHING in names:
            return {}

        return {
            "lines": [
                self.workshop.line(None if name == "unknown" else name, grams, channel=None)
                for name in names
            ]
        }

    def finish(self) -> None:
        """ "Enter grams", with those of Black A alone."""
        times = {"started_at": at("18:01").isoformat(), "ended_at": at("18:40").isoformat()}
        lines = self._lines(["Black A"], "9")
        self.workshop.confirm(self.print_id, times=times, **lines)

    def undo_slot(self) -> None:
        """The last slot change, on the Activity page."""
        self.undo_last("slot.assigned")

    def undo_last(self, action: str) -> None:
        with self.workshop.factory.begin() as session:
            wanted = ActivityFilter(actions=(action,))
            [entry], _ = activity.list_events(session, wanted, limit=1)
            spools.undo(session, OWNER, entry.id)

        # What Filament does after it. This reads the ledger, and reports nothing about the print.
        self.workshop.read_usage_again(UUID(self.print_id))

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

    def check_nothing_waits(self) -> None:
        """The print stays confirmed as it is, and Black C has its 14 g free."""
        for _ in range(2):
            assert self.workshop.new_plates("Black C") == [14]
            assert self.print_id not in self.workshop.to_confirm()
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

    # 30 December: "A print logged by hand without a spool holds NO spool."
    free = 0 if line == "Black A" else 14
    assert case.workshop.new_plates("Black C") == [free]
    assert "Black C" in case.asks_about()
    case.a_minute_later()
    assert case.workshop.new_plates("Black C") == [free]
    assert "Black C" in case.asks_about()

    # Leaving it out of the form is no answer.
    case.finish()
    case.check(is_held=True)
    assert None not in case.asks_about()

    # 0 g is.
    workshop = case.workshop
    lines = [
        workshop.line("Black A", "9", channel=None),
        workshop.line("Black C", "0", channel=1),
    ]
    number = workshop.get(case.print_id)["settlement_number"]
    workshop.confirm(case.print_id, lines=lines, corrects=number)
    case.a_minute_later()
    assert workshop.new_plates("Black C") == [14]
    assert workshop.to_confirm() == {}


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
    """``line``: how it was logged. Of a print that still runs, the spool can be named when it is
    finished."""
    case.fill(before)
    case.swap(during)

    if line == "ended":
        case.log_ended("Black A")
    else:
        case.log_running(line)
        # 30 December: "A print logged by hand without a spool holds NO spool."
        assert case.workshop.new_plates("Black C") == [14]
        case.finish()

    case.check(is_held=False)


# What is in slot 1 before the print, what goes in it until the print is logged, and afterwards.
COMES_BACK = [
    ("Black C", [("Black A", "18:10")], [("Black C", "18:20")]),
    ("Black C", [("Black A", "17:30")], [("Black C", "18:20")]),
    ("Black C", [], [("empty", "18:10"), ("Black C", "18:20")]),
    ("Black C", [], [("unknown", "18:10"), ("Black C", "18:20")]),
    ("Black A", [("Black C", "18:10"), ("Black A", "18:15")], [("Black C", "18:20")]),
    ("White", [("Black C", "18:10"), ("empty", "18:15")], [("Black C", "18:20")]),
]


@pytest.mark.parametrize("is_ended", [True, False], ids=["ended", "still printing"])
@pytest.mark.parametrize(("before", "known", "later"), COMES_BACK, ids=str)
def test_a_known_spool_that_is_put_in_again_afterwards_is_held(
    case: Case,
    before: str,
    known: list[tuple[str, str]],
    later: list[tuple[str, str]],
    *,
    is_ended: bool,
) -> None:
    case.fill(before)

    for content, since in known:
        case.set_slot(1, content, since)

    if is_ended:
        case.log_ended("Black A")
    else:
        case.log_running("Black A")

    assert case.workshop.new_plates("Black C") == [14]

    for content, since in later:
        case.set_slot(1, content, since)

    assert case.workshop.new_plates("Black C") == [0]
    assert "Black C" in case.asks_about()

    if not is_ended:
        case.finish()

    case.check(is_held=True)


@pytest.mark.parametrize("is_ended", [True, False], ids=["ended", "still printing"])
@pytest.mark.parametrize("start", ["17:30", "18:10"])
def test_the_spool_from_before_is_held_when_it_turns_out_to_have_stayed_longer(
    case: Case, start: str, *, is_ended: bool
) -> None:
    """D4, '"Since when" corrected to a later moment': Black C was in the slot until 18:20, longer
    than anybody knew when Black A was named. With the correction undone it wasn't."""
    case.set_slot(1, "Black C", "17:00")
    case.set_slot(1, "Black A", start)
    log = case.log_ended if is_ended else case.log_running
    log("Black A")
    assert case.workshop.new_plates("Black C") == [14]

    case.set_slot(1, "Black A", "18:20")
    assert case.workshop.new_plates("Black C") == [0]
    assert "Black C" in case.asks_about()

    case.undo_slot()
    assert case.workshop.new_plates("Black C") == [14]
    assert "Black C" not in case.asks_about()

    case.set_slot(1, "Black A", "18:20")

    if not is_ended:
        case.finish()

    case.check(is_held=True)


@pytest.mark.parametrize(("left", "is_held"), [("18:20", True), ("18:50", False)])
def test_an_undone_swap_right_after_saving_makes_the_spool_before_it_stay_longer(
    case: Case, left: str, *, is_held: bool
) -> None:
    """The print ended at 18:40, so only what the slot had until then matters."""
    case.set_slot(1, "Black C", "18:10")
    case.set_slot(1, "White", left)
    case.log_ended("Black A")
    assert case.workshop.new_plates("Black C") == [14]

    case.undo_slot()

    assert case.workshop.new_plates("Black C") == [0 if is_held else 14]
    case.a_minute_later()
    case.check(is_held=is_held)


def test_c60_the_undo_of_the_change_to_the_named_spool_brings_the_other_one(case: Case) -> None:
    """D4, criterion 60. 176 g on Black C with 162 g reserved: 14 g is free."""
    case.set_slot(1, "Black C", "17:00")
    case.set_slot(1, "Black A", "18:10")
    case.log_ended("Black A")
    case.check(is_held=False)

    case.undo_slot()
    case.check(is_held=True)
    # 183 g less the 9 g, which stay on the spool that the owner named.
    assert case.workshop.net("Black A") == 174

    case.undo_last("slot.undone")
    case.check(is_held=False)

    case.undo_last("slot.put_back")
    case.check(is_held=True)

    case.set_slot(3, "Black A", "17:00")
    case.check(is_held=False)
    assert case.workshop.net("Black A") == 174


def test_c60_an_answer_with_grams_outlives_the_undo_of_the_undo(case: Case) -> None:
    case.set_slot(1, "Black C", "17:00")
    case.set_slot(1, "Black A", "18:10")
    case.log_ended("Black A")
    case.undo_slot()
    workshop = case.workshop
    lines = [
        workshop.line("Black A", "6", channel=None),
        workshop.line("Black C", "3", channel=1),
    ]
    number = workshop.get(case.print_id)["settlement_number"]
    workshop.confirm(case.print_id, lines=lines, corrects=number)

    case.undo_last("slot.undone")

    assert workshop.net("Black C") == 173
    assert workshop.to_confirm() == {}


@pytest.mark.parametrize(
    "later",
    [
        # White goes in after the print, that is undone, and put back.
        ["White 19:30", "undo", "put back"],
        # Black A goes in after the print, and then turns out to be in it since 19:00.
        ["Black A 18:50", "Black A 19:00"],
    ],
    ids=["put back", "since when"],
)
def test_a_change_after_the_print_keeps_what_an_undo_brought_back(
    case: Case, later: list[str]
) -> None:
    """Black C has 14 g free, and nothing for new plates from the undo on."""
    case.set_slot(1, "Black C", "17:00")
    case.set_slot(1, "Black A", "18:10")
    case.log_ended("Black A")
    case.undo_slot()
    case.check(is_held=True)

    for step in later:
        if step == "undo":
            case.undo_slot()
        elif step == "put back":
            case.undo_last("slot.undone")
        else:
            content, since = step.rsplit(" ", 1)
            case.set_slot(1, content, since)

        case.check(is_held=True)

    assert case.workshop.net("Black A") == 174


def test_an_undo_after_the_print_asks_nothing_about_a_question_that_was_left(case: Case) -> None:
    """Black A was in the slot when it was logged, and H33.7 about Black C got "Leave it"."""
    case.log_ended("Black A")
    case.set_slot(1, "Black C", "17:30")
    case.check_nothing_waits()

    case.set_slot(1, "White", "19:30")
    case.undo_slot()

    case.check_nothing_waits()
    assert case.workshop.net("Black A") == 174
    # "Change" has a line for every spool that was in the slot (D6, "Filament lines").
    assert case.asks_about() == {"Black A", "Black C"}


@pytest.mark.parametrize("is_ended", [True, False], ids=["ended", "still printing"])
@pytest.mark.parametrize(("since", "is_held"), [("17:00", False), ("18:10", True)])
def test_c62_a_spool_entered_beside_one_in_no_slot(
    case: Case, since: str, *, is_held: bool, is_ended: bool
) -> None:
    """D4, criterion 62: slot 1 is Unknown and Black A in no slot."""
    case.set_slot(1, "unknown", "17:00")
    log = case.log_ended if is_ended else case.log_running
    log("Black A")

    case.set_slot(1, "Black C", since)

    assert case.workshop.new_plates("Black C") == [0 if is_held else 14]
    assert ("Black C" in case.asks_about()) == is_held

    if not is_ended:
        case.finish()

    case.check(is_held=is_held)
    assert case.workshop.net("Black A") == 174


@pytest.mark.parametrize("is_ended", [True, False], ids=["ended", "still printing"])
@pytest.mark.parametrize(
    ("black_c", "white", "is_held"),
    [("17:00", "17:30", False), ("17:00", "18:10", False), ("18:10", "18:20", True)],
)
def test_c62_an_undo_beside_a_spool_in_no_slot(
    case: Case, black_c: str, white: str, *, is_held: bool, is_ended: bool
) -> None:
    case.set_slot(1, "Black C", black_c)
    case.set_slot(1, "White", white)
    log = case.log_ended if is_ended else case.log_running
    log("Black A")
    assert case.workshop.new_plates("Black C") == [14]

    case.undo_slot()

    assert case.workshop.new_plates("Black C") == [0 if is_held else 14]

    if not is_ended:
        case.finish()

    case.check(is_held=is_held)


def test_c62_without_a_start_a_confirmed_print_asks_about_a_spool_from_long_before(
    case: Case,
) -> None:
    workshop = case.workshop
    case.set_slot(1, "unknown", "17:00")
    case.print_id = workshop.log(
        name="Clip",
        printer_id=str(workshop.printer_id),
        ended_at="18:40",
        # Black A was weighed that morning. Without a start, that is asked about too.
        lines=[workshop.line("Black A", "9", channel=None, after_weigh_in_g="9")],
    )["id"]

    case.set_slot(1, "Black C", "17:00")

    case.check(is_held=True)


def test_c59_an_earlier_unknown_moment_entered_after_an_undo_is_news(case: Case) -> None:
    """Unknown since 18:20 when it was logged. That is undone, and 18:10 is entered in its place."""
    case.set_slot(1, "unknown", "18:20")
    case.log_running("Black A")
    assert case.asks_about() == {"Black A"}
    assert case.workshop.new_plates("Black C") == [14]

    case.undo_last("slot.cleared")
    assert case.asks_about() == {"Black A"}
    case.set_slot(1, "unknown", "18:10")

    assert case.asks_about() == {"Black A", None}
    assert case.workshop.new_plates("Black C") == [0]


def test_c59_a_slot_that_is_unknown_again_since_a_known_moment_adds_nothing(case: Case) -> None:
    case.set_slot(1, "unknown", "18:05")
    case.set_slot(1, "Black A", "18:10")
    case.log_running("Black A")

    case.undo_slot()

    assert case.workshop.new_plates("Black C") == [14]
    assert case.asks_about() == {"Black A"}


def test_another_start_of_the_print_frees_no_spool(case: Case) -> None:
    """Black C was in the slot since 18:10, so for the whole of a print that began at 18:15."""
    case.log_running("Black A")
    case.set_slot(1, "Black C", "18:10")
    assert case.workshop.new_plates("Black C") == [0]

    times = {"started_at": at("18:15").isoformat(), "ended_at": None}
    assert case.workshop.send(case.print_id, "confirm", times=times).status_code == 200

    assert case.workshop.new_plates("Black C") == [0]
    assert "Black C" in case.asks_about()
    case.finish()
    case.check(is_held=True)


def test_a_known_swap_that_turns_out_to_be_later_holds_nothing(case: Case) -> None:
    case.set_slot(1, "Black C", "18:10")
    case.log_ended("Black A")

    case.set_slot(1, "Black C", "18:20")

    case.check(is_held=False)


def test_the_named_spool_in_another_slot_later_frees_nothing(case: Case) -> None:
    """Black A was in no slot until 18:30, so the print may have used Black C from 18:20."""
    case.set_slot(1, "unknown", "17:00")
    case.log_ended("Black A")
    case.set_slot(1, "Black C", "18:20")
    case.check(is_held=True)

    case.set_slot(3, "Black A", "18:30")

    case.check(is_held=True)


def test_a_start_that_nobody_gave_can_lie_before_the_swap(case: Case) -> None:
    workshop = case.workshop
    case.log_running("Black A")
    times = {"started_at": None, "ended_at": None}
    assert workshop.send(case.print_id, "confirm", times=times).status_code == 200
    case.a_minute_later()

    case.set_slot(1, "Black C", "18:10")

    assert workshop.new_plates("Black C") == [0]
    case.finish()
    case.check(is_held=True)


def test_a_swap_after_logging_without_a_spool_stays_open(case: Case) -> None:
    case.log_ended(NOTHING)
    case.swap(["Black C"])
    # 30 December: "A print logged by hand without a spool holds NO spool."
    assert case.workshop.new_plates("Black C") == [14]
    assert "Black C" in case.asks_about()

    case.finish()

    case.check(is_held=True)


def test_a_slot_that_becomes_unknown_again_is_news_too(case: Case) -> None:
    case.set_slot(1, "unknown", "18:10")
    case.set_slot(1, "Black A", "18:15")
    case.log_running("Black A")
    assert case.workshop.new_plates("Black C") == [14]

    case.set_slot(1, "unknown", "18:20")

    assert case.workshop.new_plates("Black C") == [0]


@pytest.mark.parametrize("change", ["undo", "White"])
@pytest.mark.parametrize("is_minute_later", [False, True], ids=["at once", "a minute later"])
def test_a_spool_with_its_own_line_stays_held_when_its_slot_is_corrected(
    case: Case, change: str, *, is_minute_later: bool
) -> None:
    """No report of the print comes in between, so the ledger has to know both spools."""
    case.set_slot(1, "Black C", "18:10")
    case.log_running("Black A", "Black C")
    assert case.asks_about() == {"Black A", "Black C"}
    assert len(case.workshop.form(case.print_id)["lines"]) == 2

    if change == "undo":
        case.undo_slot()
    else:
        case.set_slot(1, change, "18:10")

    if is_minute_later:
        case.a_minute_later()

    assert case.workshop.new_plates("Black A", "Black C") == [0, 0]
    assert {"Black A", "Black C"} <= case.asks_about()


def test_the_named_spool_stays_held_when_its_own_slot_change_is_undone(case: Case) -> None:
    """Black C was in the slot at the start, as far as anybody knew when it was logged."""
    case.set_slot(1, "Black C", "17:30")
    case.log_running("Black C")

    case.undo_slot()

    assert case.workshop.new_plates("Black C") == [0]
    assert "Black C" in case.asks_about()


@pytest.mark.parametrize("before", ["Black A", "White"])
def test_a_spool_that_the_owner_replaces_on_its_line_is_free(case: Case, before: str) -> None:
    case.fill(before)
    case.set_slot(1, "Black C", "18:10")
    case.log_running("Black C")
    assert case.workshop.new_plates("Black C") == [0]

    case.finish()

    case.check(is_held=False)
    assert case.workshop.to_confirm() == {}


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


def test_a_slot_that_becomes_unknown_after_confirming_holds_nothing(case: Case) -> None:
    """The owner named the spool (D4, "Spool changed in the middle of a print")."""
    case.log_ended("Black A")

    case.swap(["unknown"])

    case.check(is_held=False)
    assert case.workshop.to_confirm() == {}


def test_every_named_spool_stays_held_when_nobody_knows_the_start(case: Case) -> None:
    """Black A was in no slot. White takes the place of Black C, which has a line of its own."""
    workshop = case.workshop
    case.set_slot(1, "Black C", "17:00")
    names = ("Black A", "Black C")
    lines = [workshop.line(name, None, channel=None) for name in names]
    case.print_id = workshop.log(
        result=None,
        name="Clip",
        status="started",
        printer_id=str(workshop.printer_id),
        lines=lines,
    )["id"]

    with workshop.factory.begin() as session:
        change = SlotChange(
            workshop.slots_id, SlotKind.FEEDER, 1, workshop.spools["White"], None, move=True
        )
        spools.assign_slot(session, OWNER, change)

    assert workshop.new_plates(*names, "White") == [0, 0, 0]
    assert case.asks_about() == {*names, "White"}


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
            workshop.slots_id, SlotKind.FEEDER, 1, workshop.spools["Black C"], None, move=True
        )
        spools.assign_slot(session, OWNER, change)

    assert workshop.new_plates("Black C") == [0]
    assert "Black C" in case.asks_about()

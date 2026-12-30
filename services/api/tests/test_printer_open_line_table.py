"""Every way to save what a print used, for every kind of print: the line "Unknown spool" stays open
exactly when the form asked about it, and only then the other spools stay held.

The print ran from 18:01 to 18:40. What was in its slot, or in the holder of a printer for one
spool, was Unknown until Black A was named in it at 18:15. The owner only ever gives the grams of
Black A. Black C (176 g, on the shelf) may be the unknown one.

"No slots": the printer didn't say from which slots it printed a plate in black and white. Its form
then has an unknown spool for each colour, and Black A only answers for one of them.
"""

from collections.abc import Callable
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest

from filamentry.activity.contracts import OWNER
from filamentry.core.errors import ConflictError
from filamentry.printer import service as printer
from filamentry.printer.contracts import Capability, CapabilitySupport
from filamentry.printer.models import Printer
from filamentry.spools import service as spools
from filamentry.spools.administration import NewReading
from filamentry.spools.contracts import SlotChange, SlotKind
from tests.filament_scene import at
from tests.test_printer_results_support import Workshop, workshop

pytestmark = pytest.mark.postgres
__all__ = ["workshop"]


class Case:
    """One print on one kind of printer."""

    def __init__(self, workshop: Workshop, origin: str, place: str) -> None:
        self.workshop = workshop
        self.is_by_hand = origin == "by hand"
        self.place = place
        self.channel = 1 if place == "slots" else None
        self.plate_id: UUID | None = None
        workshop.swap(1, None, "08:10")

        if place == "no slots":
            workshop.swap(2, None, "08:10")
            workshop.model("Label")
            self.plate_id = workshop.two_colour_plate("Label", "01")

        with workshop.factory.begin() as session:
            if place == "holder":
                shown = session.get_one(Printer, workshop.printer_id)
                shown.capabilities = {
                    **shown.capabilities,
                    Capability.CHANNELS: CapabilitySupport.UNSUPPORTED,
                }

        self.name_black_a("18:15")

    def name_black_a(self, since: str) -> None:
        is_holder = self.place == "holder"
        change = SlotChange(
            self.workshop.slots_id,
            SlotKind.EXTERNAL if is_holder else SlotKind.FEEDER,
            None if is_holder else 1,
            self.workshop.spools["Black A"],
            at(since),
        )

        with self.workshop.factory.begin() as session:
            spools.assign_slot(session, OWNER, change)

    # --- The print ---

    def black_a(self, grams: str) -> list[dict[str, Any]]:
        return [self.workshop.line("Black A", grams, channel=self.channel)]

    def made(self) -> str:
        """Without any line yet."""
        return self.logged() if self.is_by_hand else self.observed()

    def logged(self, **body: Any) -> str:
        logged = self.workshop.log(
            name="Clip",
            printer_id=str(self.workshop.printer_id),
            started_at="18:01",
            ended_at="18:40",
            **body,
        )
        found: str = logged["id"]

        return found

    def observed(self) -> str:
        with self.workshop.factory.begin() as session:
            scene = self.workshop._scene(session)
            channels = () if self.channel is None else (self.channel,)
            attempt = scene.start_print(
                "Clip", *channels, started="18:01", seen="18:40", plate_id=self.plate_id
            )
            scene.end(attempt, "18:40")

            return str(attempt.id)

    def beside_a_counted_print(self) -> str:
        """Another print at the same time, so that a logged one waits for "the same print?"."""
        other = self.workshop.observed("Label", 2, started="18:20", ended="18:50")
        self.workshop.confirm(other, lines=[self.workshop.line("White", "5", channel=2)])

        return str(other)

    def confirm(self, print_id: str, grams: str = "9", **more: Any) -> dict[str, Any]:
        return self.workshop.confirm(print_id, lines=self.black_a(grams), **more)

    def change(self, print_id: str) -> dict[str, Any]:
        number = self.workshop.get(print_id)["settlement_number"]

        return self.confirm(print_id, "8", corrects=number)

    # --- What it left ---

    def asks(self, print_id: str) -> bool:
        """Whether the form shows Black A and an unknown spool, and not only one of them."""
        shown = {(line["spool"] or {}).get("label") for line in self.lines(print_id)}

        return shown == {"Black A", None}

    def lines(self, print_id: str) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = self.workshop.form(print_id)["lines"]

        return found

    def check(self, print_id: str, *, is_open: bool) -> None:
        used = self.workshop.get(print_id)["usage_lines"]
        unknown = [line for line in used if line["spool_id"] is None]

        assert [line["grams"] for line in unknown] == ([None] if is_open else [])
        self.check_shown(print_id, is_open=is_open)

    def check_shown(self, print_id: str, *, is_open: bool) -> None:
        """Also for a result that isn't counted."""
        assert self.asks(print_id) == is_open
        assert self.workshop.is_held_whole("Black C") == is_open

    def check_complete(self, print_id: str, *, is_complete: bool) -> None:
        assert (print_id not in self.workshop.to_confirm()) == is_complete


# --- The ways to save -----------------------------------------------------------------------------

type Way = Callable[[Case], str]


def confirmed(case: Case) -> str:
    print_id = case.made()
    case.confirm(print_id)

    return print_id


def changed(case: Case) -> str:
    print_id = confirmed(case)
    case.change(print_id)

    return print_id


def changed_and_undone(case: Case) -> str:
    print_id = confirmed(case)
    saved = case.change(print_id)
    assert case.workshop.undo(saved["undo_id"]).status_code == 200

    return print_id


def slot_named_since(case: Case) -> str:
    """Black A turns out to have been in the slot before the print, after the line was saved. It
    stays open: only the owner can say that there was no other spool."""
    print_id = confirmed(case)
    case.name_black_a("17:50")
    case.workshop.read_usage_again(UUID(print_id))

    return print_id


def slot_named_since_and_changed(case: Case) -> str:
    print_id = slot_named_since(case)
    case.change(print_id)

    return print_id


def with_other_times(case: Case) -> str:
    """Only a print logged by hand has times of the owner."""
    print_id = confirmed(case)
    _move(case, print_id)

    return print_id


def _move(case: Case, print_id: str) -> None:
    times = {"started_at": at("18:02").isoformat(), "ended_at": at("18:41").isoformat()}
    assert case.workshop.send(print_id, "confirm", times=times).status_code == 200


def put_back(case: Case) -> str:
    print_id = confirmed(case)
    _remove_and_put_back(case, print_id)

    return print_id


def _remove_and_put_back(case: Case, print_id: str) -> None:
    assert case.workshop.send(print_id, "remove").status_code == 200
    assert not case.workshop.is_held_whole("Black C")
    version = case.workshop.get(print_id)["version"]
    assert case.workshop.send(print_id, "put-back", version=version).status_code == 200


def two_prints(case: Case) -> str:
    other = case.beside_a_counted_print()
    print_id = case.made()
    asked = case.asks(print_id)
    saved = case.confirm(print_id)
    assert saved["waiting_because"] == "same_print"
    case.check_shown(print_id, is_open=asked)
    case.workshop.send(print_id, "not-the-same", other_attempt_id=other)

    return print_id


def weighed(case: Case) -> str:
    print_id = case.made()

    with case.workshop.factory.begin() as session:
        reading = NewReading(gross_g=Decimal(374), measured_at=at("19:00"))
        black_a = case.workshop.spools["Black A"]
        printer.confirm_from_weighing(
            session, OWNER, black_a, UUID(print_id), reading, str(uuid4())
        )

    return print_id


def merged_with_a_log(case: Case) -> str:
    """The log has its result, and the print of the printer stays."""
    observed, logged = case.observed(), case.logged()
    case.confirm(logged)
    merged = case.workshop.merge(observed, logged)
    assert merged["id"] == observed
    case.check_shown(observed, is_open=True)
    case.confirm(observed)

    return observed


def logged_with_lines(case: Case) -> str:
    return case.logged(lines=case.black_a("9"))


def logged_with_lines_and_changed(case: Case) -> str:
    print_id = logged_with_lines(case)
    case.change(print_id)

    return print_id


def logged_with_lines_and_moved(case: Case) -> str:
    print_id = logged_with_lines(case)
    _move(case, print_id)

    return print_id


def logged_with_lines_and_put_back(case: Case) -> str:
    print_id = logged_with_lines(case)
    _remove_and_put_back(case, print_id)

    return print_id


def logged_with_lines_and_two_prints(case: Case) -> str:
    other = case.beside_a_counted_print()
    print_id = logged_with_lines(case)
    assert case.workshop.get(print_id)["waiting_because"] == "same_print"
    case.check_shown(print_id, is_open=False)
    case.workshop.send(print_id, "not-the-same", other_attempt_id=other)

    return print_id


# --- The table ------------------------------------------------------------------------------------

EVERYWHERE: tuple[Way, ...] = (confirmed, changed, changed_and_undone)
ONLY_BY_HAND: tuple[Way, ...] = (with_other_times, put_back, two_prints)
LOGGED_WITH_LINES: tuple[Way, ...] = (
    logged_with_lines,
    logged_with_lines_and_changed,
    logged_with_lines_and_moved,
    logged_with_lines_and_put_back,
    logged_with_lines_and_two_prints,
)

# Whether the line stays open. Of a print logged by hand on a printer with slots nobody knows the
# slot, so its form has one line for one spool, and Black A is the answer.
TABLE: list[tuple[Way, str, str, bool]] = [
    *((way, "observed", place, True) for way in EVERYWHERE for place in ("slots", "holder")),
    *((way, "by hand", "slots", False) for way in (*EVERYWHERE, *ONLY_BY_HAND)),
    *((way, "by hand", "holder", True) for way in (*EVERYWHERE, *ONLY_BY_HAND)),
    *((way, "by hand", place, False) for way in LOGGED_WITH_LINES for place in ("slots", "holder")),
    *((way, "observed", "no slots", True) for way in EVERYWHERE),
    *(
        (way, "observed", place, True)
        for way in (slot_named_since, slot_named_since_and_changed)
        for place in ("slots", "holder")
    ),
    *((merged_with_a_log, "observed", place, True) for place in ("slots", "holder")),
    (weighed, "observed", "slots", True),
    (weighed, "observed", "holder", True),
    (weighed, "by hand", "holder", True),
]


@pytest.mark.parametrize(
    ("way", "origin", "place", "is_open"),
    TABLE,
    ids=[f"{way.__name__}-{origin}-{place}" for way, origin, place, _ in TABLE],
)
def test_the_unknown_spool_stays_open_exactly_when_the_form_asked(
    workshop: Workshop, way: Way, origin: str, place: str, is_open: bool
) -> None:
    case = Case(workshop, origin, place)

    print_id = way(case)

    case.check(print_id, is_open=is_open)
    case.check_complete(print_id, is_complete=not is_open)


@pytest.mark.parametrize("place", ["slots", "holder"])
@pytest.mark.parametrize("origin", ["observed", "by hand"])
def test_what_saves_nothing_leaves_everything_held(
    workshop: Workshop, origin: str, place: str
) -> None:
    """Accepting refuses such a print, and the undo of the first answer takes the open line back."""
    case = Case(workshop, origin, place)
    print_id = case.made()
    asked = case.asks(print_id)
    assert asked == ((origin, place) != ("by hand", "slots"))
    # Phone decision 1: "A print logged by hand without a spool holds NO spool."
    assert workshop.is_held_whole("Black C") == (origin == "observed")

    assert workshop.accept(*workshop.waiting()["needs_number"])["accepted"] == []
    saved = case.confirm(print_id)
    assert workshop.undo(saved["undo_id"]).status_code == 200

    assert workshop.get(print_id)["usage_lines"] == []
    assert case.asks(print_id) == asked
    # Phone decision 1: "A print logged by hand without a spool holds NO spool."
    assert workshop.is_held_whole("Black C") == (origin == "observed")
    case.check_complete(print_id, is_complete=False)


def test_a_weighing_says_nothing_about_a_logged_print_from_an_unknown_slot(
    workshop: Workshop,
) -> None:
    """The cell that the table leaves out: nobody knows that Black A was in that print."""
    case = Case(workshop, "by hand", "slots")

    with pytest.raises(ConflictError) as refused:
        weighed(case)

    assert refused.value.code == "print_not_measured"
    # Phone decision 1: "A print logged by hand without a spool holds NO spool."
    assert not workshop.is_held_whole("Black C")

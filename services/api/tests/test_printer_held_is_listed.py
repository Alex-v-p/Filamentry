"""No spool is held whole by a confirmed print that isn't in "Prints to confirm", and the other way
round (D6, routes 34, 37 and 44).

Clip prints from slot 1, 18:01 to 18:40, and is confirmed with 9 g on Black A. Then the slot turns
out to have had something else for a part of that time. Black C (14 g that isn't reserved), Black D
(100 g) and White are the others. Every step is one that the owner can take on the Filament and
Printer pages.
"""

from typing import Any
from uuid import UUID

import pytest

from filamentry.printer import filament_use
from filamentry.printer.models import Attempt
from tests.filament_scene import at
from tests.test_printer_results_support import Workshop, key, workshop

pytestmark = pytest.mark.postgres
__all__ = ["workshop"]

FILAMENT = "/api/v1/filament"


class Owner:
    """Takes the steps by name, and looks after each whether what is held is also listed."""

    def __init__(self, workshop: Workshop, *, is_by_hand: bool) -> None:
        self.workshop = workshop
        self._slot_events: list[str] = []
        self._undo_id = ""

        if is_by_hand:
            self.print_id: str = workshop.log(
                result=None,
                name="Clip",
                status="started",
                printer_id=str(workshop.printer_id),
                started_at="18:01",
                lines=[workshop.line("Black A", None)],
            )["id"]
        else:
            self.print_id = str(workshop.observed("Clip", started="18:01", ended="18:40"))

        self._is_by_hand = is_by_hand

        with workshop.factory.begin() as session:
            workshop.spools["Black D"] = workshop._scene(session).add("Black D", 100)

    def do(self, step: str) -> None:
        match step.split(" "):
            case ["confirm"]:
                self._confirm(("Black A", "9"))
            case ["answer", "unknown", grams]:
                self._confirm(("Black A", "9"), (None, None if grams == "?" else grams))
            case ["answer", "C", grams]:
                self._confirm(("Black A", "9"), ("Black C", None if grams == "?" else grams))
            case ["undo"]:
                assert self.workshop.undo(self._undo_id).status_code == 200
            case ["remove"]:
                self._keep(self.workshop.send(self.print_id, "remove"))
            case ["merge"]:
                self._merge()
            case ["undo", "slot"]:
                self._undo_slot()
            case ["slot", content, since]:
                self.set_slot(content, since)
            case _:
                raise AssertionError(step)

        self.check_listed()

    # --- The print ---

    def _confirm(self, *used: tuple[str | None, str | None]) -> None:
        number = self.workshop.get(self.print_id)["settlement_number"]
        lines = [self.workshop.line(spool, grams) for spool, grams in used]
        more: dict[str, Any] = {}

        if self._is_by_hand and number is None:
            more["times"] = {
                "started_at": at("18:01").isoformat(),
                "ended_at": at("18:40").isoformat(),
            }

        saved = self.workshop.confirm(self.print_id, lines=lines, corrects=number, **more)
        self._undo_id = saved["undo_id"] or ""

    def _keep(self, response: Any) -> None:
        assert response.status_code == 200, response.text
        self._undo_id = response.json()["undo_id"]

    def _merge(self) -> None:
        """With another record of the same print."""
        if self._is_by_hand:
            other = str(self.workshop.observed("Clip", started="18:02", ended="18:39"))
        else:
            other = self.workshop.log(name="Clip", started_at="18:02", ended_at="18:39")["id"]

        merged = self.workshop.merge(self.print_id, other, keep_result=self.print_id)
        self._undo_id = merged["undo_id"]

    # --- The slot ---

    def slot_change(self, content: str, since: str) -> dict[str, Any]:
        body: dict[str, Any] = {
            "printer_id": str(self.workshop.printer_id),
            "slot_kind": "feeder",
            "channel": 1,
            "move": True,
            "since": at(since).isoformat(),
        }

        if content in ("unknown", "empty"):
            return {**body, "content": content}

        spool_id = str(self.workshop.spools[f"Black {content}"])

        return {**body, "content": "spool", "spool_id": spool_id}

    def set_slot(self, content: str, since: str) -> dict[str, Any]:
        body = self.slot_change(content, since)
        response = self.workshop.client.put(f"{FILAMENT}/slots", json=body, headers=key())
        assert response.status_code == 200, response.text
        changed: dict[str, Any] = response.json()
        self._slot_events.append(changed["event_id"])

        return changed

    def _undo_slot(self) -> None:
        url = f"{FILAMENT}/undo/{self._slot_events.pop()}"
        response = self.workshop.client.post(url, json={}, headers=key())
        assert response.status_code == 200, response.text

    # --- What it says ---

    def is_listed(self) -> bool:
        return self.print_id in self.workshop.to_confirm()

    def asks_about(self) -> set[str | None]:
        lines = self.workshop.form(self.print_id)["lines"]

        return {(line["spool"] or {}).get("label") for line in lines}

    def check_listed(self) -> None:
        """Right after the step and a minute later."""
        for _ in range(2):
            if self.workshop.get(self.print_id)["usage_confirmed"]:
                held = [name for name in self.workshop.spools if self._is_held(name)]
                assert self.is_listed() == bool(held), held

            filament_use.report_every_minute(self.workshop.factory)

    def _is_held(self, spool: str) -> bool:
        return any(
            hold.grams is None and hold.counts and str(hold.print_id) == self.print_id
            for hold in self.workshop.free(spool).holds
        )


# The steps after confirming, and which other spool the print asks about at the end.
UNKNOWN = "unknown"
TABLE: list[tuple[str, str | None]] = [
    ("confirm", None),
    # Before the print it says nothing about it (D4, "Slots").
    ("confirm, slot unknown 18:00", None),
    ("confirm, slot unknown 18:20", UNKNOWN),
    ("slot unknown 18:20, confirm", UNKNOWN),
    ("confirm, slot unknown 18:50", None),
    ("confirm, slot empty 18:20", None),
    ("confirm, slot unknown 18:20, undo slot", None),
    ("confirm, slot unknown 18:20, answer unknown 0", None),
    ("confirm, slot unknown 18:20, answer unknown 0, undo", UNKNOWN),
    ("confirm, slot unknown 18:20, answer unknown ?", UNKNOWN),
    ("confirm, slot unknown 18:20, answer unknown 4", UNKNOWN),
    # Leaving it out of the form is no answer.
    ("confirm, slot unknown 18:20, confirm", UNKNOWN),
    # Once per slot.
    ("confirm, slot unknown 18:20, answer unknown 0, undo slot, slot unknown 18:30", None),
    # One that is named there later is another spool.
    ("confirm, slot unknown 18:20, answer unknown 0, slot C 18:30", "Black C"),
    ("confirm, slot C 18:20", "Black C"),
    ("confirm, slot C 18:20, answer C ?", "Black C"),
    ("confirm, slot C 18:20, answer C 0", None),
    ("confirm, slot C 18:20, undo slot", None),
    ("confirm, slot C 18:20, answer C 0, slot unknown 18:30", UNKNOWN),
    # The other record leaves again with the undo.
    ("confirm, slot C 18:20, merge, undo", "Black C"),
    ("confirm, merge, slot C 18:20, undo", "Black C"),
    ("confirm, slot unknown 18:20, merge, undo", UNKNOWN),
    ("confirm, merge, slot unknown 18:20, undo", UNKNOWN),
    ("confirm, slot C 18:20, answer C 0, merge, undo", None),
    ("confirm, slot unknown 18:20, answer unknown 0, merge, undo", None),
]
ONLY_BY_HAND: list[tuple[str, str | None]] = [
    ("confirm, slot C 18:20, remove, undo", "Black C"),
    ("confirm, remove, slot C 18:20, undo", "Black C"),
    ("confirm, slot unknown 18:20, remove, undo", UNKNOWN),
    ("confirm, remove, slot unknown 18:20, undo", UNKNOWN),
    ("confirm, slot C 18:20, answer C 0, remove, undo", None),
]
# The owner named the spool of a print logged by hand, so a slot that becomes unknown after it was
# confirmed asks nothing (D4, "Spool changed in the middle of a print").
NOTHING_BY_HAND = {
    "confirm, slot unknown 18:20",
    "confirm, slot unknown 18:20, answer unknown 0, undo",
    "confirm, slot unknown 18:20, confirm",
    "confirm, slot C 18:20, answer C 0, slot unknown 18:30",
    "confirm, slot unknown 18:20, merge, undo",
    "confirm, merge, slot unknown 18:20, undo",
    "confirm, slot unknown 18:20, remove, undo",
    "confirm, remove, slot unknown 18:20, undo",
}


@pytest.mark.parametrize(
    ("is_by_hand", "steps", "asked"),
    [
        *((False, *row) for row in TABLE),
        *(
            (True, steps, None if steps in NOTHING_BY_HAND else asked)
            for steps, asked in (*TABLE, *ONLY_BY_HAND)
        ),
    ],
    ids=str,
)
def test_what_the_slot_turns_out_to_have_had_is_held_and_listed(
    workshop: Workshop, steps: str, asked: str | None, *, is_by_hand: bool
) -> None:
    owner = Owner(workshop, is_by_hand=is_by_hand)

    for step in steps.split(", "):
        owner.do(step)

    assert owner.is_listed() == (asked is not None)

    if "merge" in steps:
        # Its own question about the same print holds spools of its own.
        return

    # Black D is on the shelf, so it can only be the unknown one.
    assert workshop.new_plates("Black D") == [0 if asked == UNKNOWN else 100]

    if asked != UNKNOWN:
        assert workshop.new_plates("Black C") == [0 if asked else 14]

    if asked is not None:
        assert (None if asked == UNKNOWN else asked) in owner.asks_about()


def test_the_change_says_which_print_waits_again(workshop: Workshop) -> None:
    owner = Owner(workshop, is_by_hand=False)
    owner.do("confirm")

    assert owner.set_slot("unknown", "18:20")["reopened_prints"] == [owner.print_id]
    assert owner.set_slot("unknown", "18:20")["reopened_prints"] == []


@pytest.mark.parametrize("content", ["C", "unknown"])
def test_a_change_while_the_print_is_busy_is_listed_a_minute_later(
    workshop: Workshop, content: str
) -> None:
    """Another request has the print, so the save of the slot can't tell it (and never waits)."""
    owner = Owner(workshop, is_by_hand=False)
    owner.do("confirm")

    with workshop.factory.begin() as busy:
        busy.get_one(Attempt, UUID(owner.print_id), with_for_update=True)

        owner.set_slot(content, "18:20")

    assert not owner.is_listed()
    filament_use.report_every_minute(workshop.factory)

    assert owner.is_listed()
    assert workshop.new_plates("Black C") == [0]


def test_a_print_that_waits_for_nothing_is_left_alone(workshop: Workshop) -> None:
    """The worker looks at every print with an open line, and changes only what is different."""
    owner = Owner(workshop, is_by_hand=False)
    owner.do("confirm")
    owner.do("slot C 18:20")
    owner.do("answer C 3")
    before = workshop.everything()

    filament_use.report_every_minute(workshop.factory)

    assert workshop.everything() == before

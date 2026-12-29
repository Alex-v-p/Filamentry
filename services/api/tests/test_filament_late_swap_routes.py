"""Moving the grams of prints that were logged by hand to the spool that was in the slot after all.

Black is in slot 1 and White in slot 2 since 08:05. A print from 10:00 to 11:00 is logged on Black,
as the form sends it: without a slot on its line. Then White turns out to have been in slot 1 since
09:00 (D4, H33.7). Everything goes through the routes, with a printer that is followed and without
one: then the slots exist, but the print belongs to no printer.
"""

from collections.abc import Iterator
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER, ActivityFilter
from filamentry.core.settings import get_settings
from filamentry.printer.models import Printer
from filamentry.spools import service as spools
from filamentry.spools.administration import NewReading, NewSpool, SpoolDescription
from tests.filament_scene import at, empty_scene, follow

pytestmark = pytest.mark.postgres

FILAMENT = "/api/v1/filament"
ATTEMPTS = "/api/v1/printer/attempts"


def keyed() -> dict[str, str]:
    return {"Idempotency-Key": str(uuid4())}


@dataclass
class Desk:
    """What the owner does in the browser."""

    client: TestClient
    factory: sessionmaker[Session]
    spools: dict[str, UUID] = field(default_factory=dict)

    def slots(self) -> dict[str, Any]:
        return self._read(self.client.get(f"{FILAMENT}/slots"))

    def put_in(self, slot: int | None, spool: str, since: str) -> dict[str, Any]:
        body = {
            "printer_id": self.slots()["printer_id"],
            "slot_kind": "external" if slot is None else "feeder",
            "channel": slot,
            "content": "spool",
            "spool_id": str(self.spools[spool]),
            "since": at(since).isoformat(),
            "move": True,
        }

        return self._read(self.client.put(f"{FILAMENT}/slots", json=body, headers=keyed()))

    def forget(self, slot: int, since: str) -> None:
        """Nobody knows what is in this slot since then."""
        body = {
            "printer_id": self.slots()["printer_id"],
            "slot_kind": "feeder",
            "channel": slot,
            "content": "unknown",
            "since": at(since).isoformat(),
        }
        self._read(self.client.put(f"{FILAMENT}/slots", json=body, headers=keyed()))

    def log(self, *lines: dict[str, Any], started: str | None = "10:00") -> str:
        body = {
            "name": "Demo wedge",
            "result": "good",
            "ended_at": at("11:00").isoformat(),
            "lines": list(lines),
        }

        if started is not None:
            body["started_at"] = at(started).isoformat()

        found: str = self._read(self.client.post(ATTEMPTS, json=body, headers=keyed()))["id"]

        return found

    def line(self, spool: str, grams: str | None, **more: Any) -> dict[str, Any]:
        """The form sends no slot for a print that was logged by hand."""
        return {
            "spool_id": str(self.spools[spool]),
            "channel": None,
            "grams": grams,
            "provenance": "manual",
            "after_weigh_in_g": None,
            "part_after_unknown": False,
            **more,
        }

    def add_spool(self, name: str, net_g: int) -> None:
        reading = NewReading(
            gross_g=Decimal(net_g) + 200, tare_g=Decimal(200), measured_at=at("08:00")
        )
        described = SpoolDescription(name, "PETG", colour_name=name)

        with self.factory.begin() as session:
            self.spools[name] = spools.add_spool(session, OWNER, NewSpool(described, reading))

    def weigh(self, spool: str, net_g: int, clock: str) -> None:
        with self.factory.begin() as session:
            reading = NewReading(gross_g=Decimal(net_g) + 200, measured_at=at(clock))
            spools.record_reading(session, OWNER, self.spools[spool], reading)

    def preview(self, asked: dict[str, Any]) -> dict[str, Any]:
        """As the dialog asks it: 0 for a line without a slot."""
        prints = asked["confirmed_prints"]
        query = {
            "to_spool_id": asked["grams_can_move_to"]["id"],
            "attempt_id": [one["attempt_id"] for one in prints],
            "settlement_number": [one["settlement_number"] for one in prints],
            "from_spool_id": [one["from_spool"]["id"] for one in prints],
            "channel": [one["channel"] or 0 for one in prints],
        }

        return self._read(self.client.get(f"{FILAMENT}/slots/late-swap/preview", params=query))

    def move(self, asked: dict[str, Any]) -> dict[str, Any]:
        """The main button of the dialog."""
        body = {
            "to_spool_id": asked["grams_can_move_to"]["id"],
            "moves": [
                {
                    "attempt_id": one["attempt_id"],
                    "settlement_number": one["settlement_number"],
                    "from_spool_id": one["from_spool"]["id"],
                    "channel": one["channel"],
                }
                for one in asked["confirmed_prints"]
            ],
        }

        return self._read(
            self.client.post(f"{FILAMENT}/slots/late-swap", json=body, headers=keyed())
        )

    def correct(self, print_id: str, line: dict[str, Any]) -> None:
        shown = self._read(self.client.get(f"{ATTEMPTS}/{print_id}"))
        body = {
            "version": shown["version"],
            "result": "good",
            "corrects": shown["settlement_number"],
            "lines": [line],
        }
        url = f"{ATTEMPTS}/{print_id}/confirm"
        self._read(self.client.post(url, json=body, headers=keyed()))

    def last_told(self, action: str) -> str:
        with self.factory() as session:
            wanted = ActivityFilter(actions=(action,))
            [entry], _ = activity.list_events(session, wanted, limit=1)

            return entry.summary

    def undo(self, *event_ids: str) -> None:
        first, *also = event_ids
        url = f"{FILAMENT}/undo/{first}"
        self._read(self.client.post(url, json={"also": also}, headers=keyed()))

    def used(self, print_id: str) -> dict[str, Decimal | None]:
        """What the page of the print has booked, by spool."""
        names = {str(spool_id): name for name, spool_id in self.spools.items()}
        found: dict[str, Decimal | None] = {}

        for line in self._read(self.client.get(f"{ATTEMPTS}/{print_id}"))["usage_lines"]:
            name = names[line["spool_id"]]
            grams = None if line["grams"] is None else Decimal(line["grams"])
            before = found.get(name, Decimal(0))
            found[name] = None if grams is None or before is None else before + grams

        return found

    def lines(self, print_id: str) -> set[tuple[str, int | None, Decimal | None]]:
        """Every booked line: its spool, slot and grams."""
        names = {str(spool_id): name for name, spool_id in self.spools.items()}
        booked = self._read(self.client.get(f"{ATTEMPTS}/{print_id}"))["usage_lines"]

        return {
            (
                names[line["spool_id"]],
                line["channel"],
                None if line["grams"] is None else Decimal(line["grams"]),
            )
            for line in booked
        }

    def left(self) -> dict[str, Decimal | None]:
        with self.factory() as session:
            free = spools.free_filament(session, self.spools.values())

        return {name: free[spool_id].net_g for name, spool_id in self.spools.items()}

    def is_at_most(self, spool: str) -> bool:
        with self.factory() as session:
            spool_id = self.spools[spool]

            return spools.free_filament(session, [spool_id])[spool_id].is_upper_bound

    def _read(self, response: Any) -> dict[str, Any]:
        assert response.status_code in (200, 201), response.text
        found: dict[str, Any] = response.json()

        return found


@pytest.fixture(params=["with a printer", "without a printer"])
def desk(
    request: pytest.FixtureRequest,
    client: TestClient,
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[Desk]:
    with session_factory.begin() as session:
        scene = empty_scene(session)
        scene.add("Black", 980)
        scene.add("White", 470)
        spool_ids = dict(scene.spools)

        if request.param == "without a printer":
            session.delete(session.get_one(Printer, scene.printer.id))

    if request.param == "with a printer":
        follow(monkeypatch)

    desk = Desk(client, session_factory, spool_ids)
    desk.put_in(1, "Black", "08:05")
    desk.put_in(2, "White", "08:05")

    yield desk

    get_settings.cache_clear()


def grams(**used: int | None) -> dict[str, Decimal | None]:
    return {name: None if value is None else Decimal(value) for name, value in used.items()}


def test_known_grams_move_and_undo_brings_them_back(desk: Desk) -> None:
    print_id = desk.log(desk.line("Black", "6"))
    asked = desk.put_in(1, "White", "09:00")
    [question] = asked["confirmed_prints"]
    assert (question["attempt_id"], question["channel"]) == (print_id, None)

    preview = desk.preview(asked)
    assert (preview["moved"], preview["left_out"]) == ([print_id], [])
    assert desk.left() == grams(Black=974, White=470)

    result = desk.move(asked)

    assert (result["moved"], result["left_out"]) == ([print_id], [])
    assert desk.used(print_id) == grams(White=6)
    assert desk.left() == grams(Black=980, White=464)

    assert len(result["event_ids"]) == 1
    desk.undo(*result["event_ids"])

    assert desk.used(print_id) == grams(Black=6)
    assert desk.left() == grams(Black=974, White=470)


def test_a_print_without_a_start_moves_too(desk: Desk) -> None:
    """The weighing of Black may lie in the print, so the form asked: only 6 g came after it."""
    print_id = desk.log(desk.line("Black", None, after_weigh_in_g="6"), started=None)

    result = desk.move(desk.put_in(1, "White", "09:00"))

    assert (result["moved"], result["left_out"]) == ([print_id], [])
    assert desk.used(print_id) == grams(White=None)
    assert desk.left() == grams(Black=980, White=464)
    assert desk.is_at_most("White")

    desk.undo(*result["event_ids"])

    assert desk.left() == grams(Black=974, White=470)


def test_unknown_grams_move_and_stay_unknown(desk: Desk) -> None:
    print_id = desk.log(desk.line("Black", None))
    asked = desk.put_in(1, "White", "09:00")

    result = desk.move(asked)

    assert (result["moved"], result["left_out"]) == ([print_id], [])
    assert desk.used(print_id) == grams(White=None)

    desk.undo(*result["event_ids"])

    assert desk.used(print_id) == grams(Black=None)


def test_what_came_after_a_weighing_moves_as_at_least_so_much(desk: Desk) -> None:
    """ "No, only what came after the weighing": the whole print is unknown, 5 g of it are not."""
    desk.weigh("Black", 980, "10:30")
    print_id = desk.log(desk.line("Black", None, after_weigh_in_g="5"))
    assert desk.left() == grams(Black=975, White=470)
    asked = desk.put_in(1, "White", "09:00")

    result = desk.move(asked)

    assert (result["moved"], result["left_out"]) == ([print_id], [])
    assert desk.used(print_id) == grams(White=None)
    assert desk.left() == grams(Black=980, White=465)

    desk.undo(*result["event_ids"])

    assert desk.used(print_id) == grams(Black=None)
    assert desk.left() == grams(Black=975, White=470)


@pytest.mark.parametrize(
    ("first", "slot", "moved_from", "expected"),
    [("White", 1, "Black", (0, 8)), ("Black", 2, "White", (8, 0))],
)
def test_only_the_named_grams_of_two_spools_without_a_slot_move(
    desk: Desk, first: str, slot: int, moved_from: str, expected: tuple[int, int]
) -> None:
    """5 g on Black and 3 g on White: what is on the other line stays there."""
    print_id = desk.log(desk.line("Black", "5"), desk.line("White", "3"))
    asked = desk.put_in(slot, first, "09:00")
    [question] = asked["confirmed_prints"]
    assert question["from_spool"]["label"] == moved_from
    assert Decimal(question["grams"]) == (5 if moved_from == "Black" else 3)

    result = desk.move(asked)

    assert result["left_out"] == []
    on_black, on_white = expected
    assert desk.used(print_id).get("Black", Decimal(0)) == on_black
    assert desk.used(print_id).get("White", Decimal(0)) == on_white
    assert desk.left() == grams(Black=980 - on_black, White=470 - on_white)

    desk.undo(*result["event_ids"])

    assert desk.used(print_id) == grams(Black=5, White=3)


@pytest.mark.parametrize("order", [("White", "Black"), ("Black", "White")])
def test_two_swapped_spools_of_one_print_each_move_their_own_grams(
    desk: Desk, order: tuple[str, str]
) -> None:
    """5 g from slot 1 and 3 g from slot 2, while the two spools were in each other's slot."""
    print_id = desk.log(desk.line("Black", "5", channel=1), desk.line("White", "3", channel=2))
    new_slot = {"White": 1, "Black": 2}
    moves = [desk.move(desk.put_in(new_slot[name], name, "09:00")) for name in order]

    assert [one["left_out"] for one in moves] == [[], []]
    assert desk.used(print_id) == grams(Black=3, White=5)
    assert desk.left() == grams(Black=977, White=465)

    for one in reversed(moves):
        desk.undo(*one["event_ids"])

    assert desk.used(print_id) == grams(Black=5, White=3)


def test_a_slot_change_that_was_undone_meanwhile_moves_nothing(desk: Desk) -> None:
    print_id = desk.log(desk.line("Black", "6"))
    asked = desk.put_in(1, "White", "09:00")
    desk.undo(asked["event_id"])

    result = desk.move(asked)

    assert (result["moved"], result["left_out"], result["event_ids"]) == ([], [print_id], [])
    assert desk.used(print_id) == grams(Black=6)


# --- Two spools of one print, both swapped (D4, criterion 64) -------------------------------------


NEW_SLOT = {"White": 1, "Black": 2}


@pytest.mark.parametrize("order", [("Black", "White"), ("White", "Black")])
@pytest.mark.parametrize(("black", "white"), [("9", "6"), (None, "6"), ("9", None), (None, None)])
def test_c64_each_save_asks_about_the_amount_of_its_own_slot(
    desk: Desk, order: tuple[str, str], black: str | None, white: str | None
) -> None:
    """Black in slot 1 and White in slot 2 then, and no slot on the lines of the print."""
    print_id = desk.log(desk.line("Black", black), desk.line("White", white))
    # What came out of the slot that this spool turns out to have been in.
    from_slot = {
        "White": None if black is None else Decimal(black),
        "Black": None if white is None else Decimal(white),
    }
    other = {"White": "Black", "Black": "White"}
    used = [desk.used(print_id)]
    left = [desk.left()]
    moves = []

    for name in order:
        asked = desk.put_in(NEW_SLOT[name], name, "09:00")
        [question] = asked["confirmed_prints"]
        asked_g = None if question["grams"] is None else Decimal(question["grams"])
        assert asked["grams_can_move_to"]["label"] == name
        assert question["from_spool"]["label"] == other[name]
        assert asked_g == from_slot[name]

        preview = desk.preview(asked)
        assert (preview["moved"], preview["left_out"]) == ([print_id], [])

        result = desk.move(asked)
        assert (result["moved"], result["left_out"]) == ([print_id], [])
        moves.append(result)
        used.append(desk.used(print_id))
        left.append(desk.left())

    assert used[-1] == from_slot

    if black is not None and white is not None:
        assert left[-1] == grams(Black=974, White=461)

    for number in (1, 0):
        desk.undo(*moves[number]["event_ids"])
        assert desk.used(print_id) == used[number]

        if black is not None and white is not None:
            assert left[number] == desk.left()


ANSWERED_LATER = [
    pytest.param(saves, answers, id=f"{saves[0]} saved first, {answers[0]} answered first")
    for saves in (("White", "Black"), ("Black", "White"))
    for answers in (("White", "Black"), ("Black", "White"))
]
# What came out of the slot that each spool turns out to have been in.
FROM_SLOT = {"White": Decimal(60), "Black": Decimal(4)}


@dataclass
class BothSaved:
    print_id: str
    # The question about each spool.
    asked: dict[str, dict[str, Any]]


@pytest.fixture(params=["with a slot on its lines", "without a slot on its lines"])
def both_saved(request: pytest.FixtureRequest, desk: Desk, saves: tuple[str, str]) -> BothSaved:
    """Black in slot 3 and White in slot 4, 500 g each. A print took 60 g of Black and 4 g of White.
    They were in each other's slot, and both changes are saved before a question is answered."""
    has_slot = request.param == "with a slot on its lines"
    new_slot = {"White": 3, "Black": 4}

    for name, slot in (("Black", 3), ("White", 4)):
        desk.weigh(name, 500, "08:06")
        desk.put_in(slot, name, "08:10")

    print_id = desk.log(
        desk.line("Black", "60", channel=3 if has_slot else None),
        desk.line("White", "4", channel=4 if has_slot else None),
    )
    assert desk.left() == grams(Black=440, White=496)
    asked = {name: desk.put_in(new_slot[name], name, "09:00") for name in saves}

    for name in saves:
        [question] = asked[name]["confirmed_prints"]
        assert Decimal(question["grams"]) == FROM_SLOT[name]

    return BothSaved(print_id, asked)


@pytest.mark.parametrize(("saves", "answers"), ANSWERED_LATER)
def test_an_answer_moves_the_grams_of_its_own_slot_or_nothing(
    desk: Desk, both_saved: BothSaved, answers: tuple[str, str]
) -> None:
    """Each is sent twice: the second time nothing moves."""
    print_id = both_saved.print_id

    for name in (answers[0], answers[0], answers[1], answers[1]):
        lines, left = desk.lines(print_id), desk.left()
        result = desk.move(both_saved.asked[name])

        if result["moved"]:
            other = "Black" if name == "White" else "White"
            before = {spool: net_g or Decimal(0) for spool, net_g in left.items()}
            assert (result["moved"], result["left_out"]) == ([print_id], [])
            assert desk.left() == {
                name: before[name] - FROM_SLOT[name],
                other: before[other] + FROM_SLOT[name],
            }
        else:
            assert (result["left_out"], result["event_ids"]) == ([print_id], [])
            assert (desk.lines(print_id), desk.left()) == (lines, left)


@pytest.mark.parametrize(("saves", "answers"), ANSWERED_LATER)
def test_two_questions_that_are_answered_after_both_saves_both_count(
    desk: Desk, both_saved: BothSaved, answers: tuple[str, str]
) -> None:
    print_id = both_saved.print_id
    moves = []
    before = []
    for name in answers:
        asked = both_saved.asked[name]
        before.append(desk.lines(print_id))
        assert desk.preview(asked)["moved"] == [print_id]
        assert desk.lines(print_id) == before[-1]
        answer = desk.move(asked)
        assert (answer["moved"], answer["left_out"]) == ([print_id], [])
        moves.append(answer["event_ids"])

    assert desk.left() == grams(Black=496, White=440)
    assert desk.lines(print_id) == {("Black", 4, Decimal(4)), ("White", 3, Decimal(60))}

    for index in (1, 0):
        desk.undo(*moves[index])
        assert desk.lines(print_id) == before[index]
    assert desk.left() == grams(Black=440, White=496)


def test_c64_two_spools_in_no_slot_then_are_never_asked_about(desk: Desk) -> None:
    desk.forget(1, "08:10")
    desk.forget(2, "08:10")
    print_id = desk.log(desk.line("Black", "9"), desk.line("White", "6"))

    for name in ("Black", "White"):
        assert desk.put_in(NEW_SLOT[name], name, "09:00")["confirmed_prints"] == []

    assert desk.used(print_id) == grams(Black=9, White=6)


def test_an_amount_that_can_be_of_two_slots_stays(desk: Desk) -> None:
    """When the print was logged, Black had gone from slot 1 to slot 3 while it ran."""
    to_slot_3 = desk.put_in(3, "Black", "10:30")
    print_id = desk.log(desk.line("Black", "9"))
    desk.undo(to_slot_3["event_id"])

    asked = desk.put_in(1, "White", "09:00")
    assert [one["attempt_id"] for one in asked["confirmed_prints"]] == [print_id]
    result = desk.move(asked)

    assert (result["moved"], result["left_out"], result["event_ids"]) == ([], [print_id], [])
    assert desk.used(print_id) == grams(Black=9)


# --- Several lines of one print from the same slot ------------------------------------------------


@pytest.fixture
def swapped(desk: Desk) -> Desk:
    """Black was in slot 1 until White went in at 10:30, and Red is in no slot."""
    desk.forget(2, "08:10")
    desk.put_in(1, "White", "10:30")
    desk.add_spool("Red", 500)

    return desk


@pytest.mark.parametrize(("black", "white"), [("4", "5"), (None, "5"), ("4", None)])
def test_moved_grams_join_the_line_of_a_spool_that_was_in_that_slot_too(
    swapped: Desk, black: str | None, white: str | None
) -> None:
    print_id = swapped.log(swapped.line("Black", black), swapped.line("White", white))
    logged = swapped.lines(print_id)
    both = None if black is None or white is None else Decimal(9)

    to_white = swapped.move(swapped.put_in(1, "White", "09:00"))
    assert (to_white["moved"], to_white["left_out"]) == ([print_id], [])
    assert swapped.lines(print_id) == {("White", 1, both)}

    asked = swapped.put_in(1, "Red", "09:00")
    assert len(asked["confirmed_prints"]) == 1
    assert swapped.preview(asked)["moved"] == [print_id]

    to_red = swapped.move(asked)
    assert (to_red["moved"], to_red["left_out"]) == ([print_id], [])
    assert swapped.lines(print_id) == {("Red", 1, both)}

    swapped.undo(*to_red["event_ids"])
    assert swapped.lines(print_id) == {("White", 1, both)}

    swapped.undo(*to_white["event_ids"])
    assert swapped.lines(print_id) == logged


def test_a_line_with_a_slot_joins_one_without_from_that_slot(swapped: Desk) -> None:
    print_id = swapped.log(swapped.line("Black", "4", channel=1), swapped.line("White", "5"))

    swapped.move(swapped.put_in(1, "White", "09:00"))

    assert swapped.lines(print_id) == {("White", 1, Decimal(9))}


@pytest.mark.parametrize(("weighed", "is_known"), [(458, True), (455, False)])
def test_a_joined_line_is_known_with_the_grams_of_the_other_slot(
    desk: Desk, weighed: int, *, is_known: bool
) -> None:
    """White gave 3 g from slot 2 and, by the form, an unknown part from slot 1 beside Black's 9 g.
    The scale says 12 g in all, so nothing else came off; with 15 g something did."""
    desk.put_in(1, "White", "10:30")
    print_id = desk.log(
        desk.line("Black", "9", channel=1),
        desk.line("White", None, channel=1),
        desk.line("White", "3", channel=2),
    )
    desk.weigh("White", weighed, "12:00")

    result = desk.move(desk.put_in(1, "White", "09:00"))

    assert result["moved"] == [print_id]
    assert desk.lines(print_id) == {
        ("White", 1, Decimal(9) if is_known else None),
        ("White", 2, Decimal(3)),
    }
    assert desk.left()["White"] == weighed


def test_a_line_that_can_be_from_two_slots_is_not_joined(desk: Desk) -> None:
    """White went from slot 2 to slot 1 while the print ran."""
    desk.put_in(1, "White", "10:30")
    print_id = desk.log(desk.line("Black", "4"), desk.line("White", "5"))

    desk.move(desk.put_in(1, "White", "09:00"))

    assert desk.lines(print_id) == {("White", None, Decimal(5)), ("White", 1, Decimal(4))}


def test_two_lines_of_one_print_move_in_one_step(desk: Desk) -> None:
    """Two colours from Black, one of them entered with its slot. It was Red in slot 1."""
    desk.add_spool("Red", 500)
    print_id = desk.log(
        desk.line("Black", "4", channel=1), desk.line("Black", "5"), desk.line("White", "3")
    )
    logged, left = desk.lines(print_id), desk.left()
    asked = desk.put_in(1, "Red", "09:00")
    assert len(asked["confirmed_prints"]) == 2

    preview = desk.preview(asked)
    assert (preview["moved"], preview["left_out"]) == ([print_id], [])

    result = desk.move(asked)
    moved = {("Red", 1, Decimal(9)), ("White", None, Decimal(3))}
    assert (result["moved"], result["left_out"]) == ([print_id], [])
    assert len(result["event_ids"]) == 1
    assert desk.lines(print_id) == moved
    assert desk.left() == grams(Black=980, White=467, Red=491)
    assert desk.last_told("ledger.corrected").startswith("Moved 9 g of Demo wedge from Black")

    # The same question answered again, on another device.
    again = desk.move(asked)
    assert (again["moved"], again["event_ids"]) == ([], [])
    assert desk.lines(print_id) == moved

    desk.undo(*result["event_ids"])
    assert (desk.lines(print_id), desk.left()) == (logged, left)


# --- What Activity says about grams of which only a part is known ---------------------------------


def test_activity_names_the_grams_that_came_after_a_weighing(desk: Desk) -> None:
    desk.weigh("Black", 980, "10:30")
    print_id = desk.log(desk.line("Black", None, after_weigh_in_g="5"))
    assert "at least 5 g of Black" in desk.last_told("attempt.logged")

    desk.correct(print_id, desk.line("Black", None, after_weigh_in_g="20"))
    assert "At least 5 g to at least 20 g." in desk.last_told("ledger.corrected")

    desk.correct(print_id, desk.line("Black", "11.55", after_weigh_in_g="11.55"))
    desk.correct(print_id, desk.line("Black", None, after_weigh_in_g="20"))
    assert "11.55 g to at least 20 g." in desk.last_told("ledger.corrected")


def test_grams_of_a_spool_that_a_correction_named_move_from_its_present_slot(desk: Desk) -> None:
    """White was recorded in slot 2 when the print was logged on Black, then in slot 3, and then the
    print was put on White. So its grams came from slot 3 only, and what is offered can be saved."""
    desk.add_spool("Grey", 300)
    print_id = desk.log(desk.line("Black", "6"))
    desk.put_in(3, "White", "09:00")
    desk.correct(print_id, desk.line("White", "6"))

    asked = desk.put_in(3, "Grey", "09:30")

    assert [one["attempt_id"] for one in asked["confirmed_prints"]] == [print_id]
    result = desk.move(asked)
    assert (result["moved"], result["left_out"]) == ([print_id], [])
    assert desk.used(print_id) == grams(Grey=6)


@pytest.mark.parametrize(("saves", "answers"), ANSWERED_LATER)
@pytest.mark.parametrize("numbered", [False, True])
def test_swapping_the_holder_and_a_feeder_keeps_each_line_separate(
    desk: Desk, saves: tuple[str, str], answers: tuple[str, str], *, numbered: bool
) -> None:
    desk.put_in(None, "Black", "08:10")
    print_id = desk.log(
        desk.line("Black", "60"), desk.line("White", "4", channel=2 if numbered else None)
    )
    positions = {"White": None, "Black": 2}
    asked = {name: desk.put_in(positions[name], name, "09:00") for name in saves}
    before = []
    moves = []
    for name in answers:
        [question] = asked[name]["confirmed_prints"]
        assert Decimal(question["grams"]) == FROM_SLOT[name]
        before.append(desk.lines(print_id))
        assert desk.preview(asked[name])["moved"] == [print_id]
        moved = desk.move(asked[name])
        assert moved["moved"] == [print_id]
        moves.append(moved["event_ids"])
        assert desk.move(asked[name])["moved"] == []

    assert desk.lines(print_id) == {("Black", 2, Decimal(4)), ("White", None, Decimal(60))}
    assert desk.left() == grams(Black=976, White=410)
    for index in (1, 0):
        desk.undo(*moves[index])
        assert desk.lines(print_id) == before[index]


@pytest.mark.parametrize("order", [("Black", "White"), ("White", "Black")])
def test_answering_the_holder_and_feeder_at_each_save(desk: Desk, order: tuple[str, str]) -> None:
    desk.put_in(None, "Black", "08:10")
    print_id = desk.log(desk.line("Black", "60"), desk.line("White", "4"))
    for name in order:
        asked = desk.put_in(None if name == "White" else 2, name, "09:00")
        [question] = asked["confirmed_prints"]
        assert Decimal(question["grams"]) == FROM_SLOT[name]
        assert desk.move(asked)["moved"] == [print_id]
    assert desk.lines(print_id) == {("Black", 2, Decimal(4)), ("White", None, Decimal(60))}

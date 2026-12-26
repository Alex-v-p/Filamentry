"""A print that is booked again is divided at the weighing that the owner's answer was about.

Black E, 500 g, prints alone. 10 g later it is weighed at 490 g and 8 g after that at 482 g, both
"After it started". It uses 3 g more, so 479 g is left. The second weighing is undone, and then the
app books the same answer again. Whatever the way, that says as much as before: at most 487 g, and
never more than the 479 g that is there for a new plate (D6, routes 34 and 35).
"""

from collections.abc import Callable
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest

from filamentry.activity.contracts import OWNER
from filamentry.filament import service as filament
from filamentry.filament.schemas_slots import LateSwapMove, LateSwapRequest
from filamentry.spools import service as spools
from filamentry.spools.administration import NewReading, WeighedWhen
from tests.filament_scene import at
from tests.test_printer_results_support import Workshop, workshop

pytestmark = pytest.mark.postgres
__all__ = ["workshop"]

USED = {"grams": "21", "after_weigh_in_g": "3"}


class Case:
    """One print on Black E, from 18:01 to 18:40."""

    def __init__(self, workshop: Workshop, *, is_by_hand: bool) -> None:
        self.workshop = workshop
        self.is_by_hand = is_by_hand

        with workshop.factory.begin() as session:
            workshop.spools["Black E"] = workshop._scene(session).add("Black E", 500)

        workshop.swap(1, "Black E", "08:10")
        self.print_id = self._logged() if is_by_hand else self._observed()

    def _observed(self) -> str:
        return str(self.workshop.observed("Clip", started="18:01"))

    def _logged(self) -> str:
        logged = self.workshop.log(
            result=None,
            name="Clip",
            status="started",
            printer_id=str(self.workshop.printer_id),
            started_at="18:01",
            lines=[self.workshop.line("Black E", None)],
        )

        return str(logged["id"])

    def weigh(self, net_g: int, clock: str, when: WeighedWhen | None) -> UUID:
        about = None if when is None else UUID(self.print_id)
        reading = NewReading(
            gross_g=Decimal(net_g) + 200,
            measured_at=at(clock),
            when=when,
            during_attempt_id=about,
        )

        with self.workshop.factory.begin() as session:
            spools.record_reading(session, OWNER, self.workshop.spools["Black E"], reading)

            return self.workshop._entry_of_weighing(session, self.workshop.spools["Black E"])

    def end(self, **used: Any) -> None:
        """It ends at 18:40 and is confirmed."""
        if self.is_by_hand:
            # "Enter grams" of a print that was logged as still printing.
            times = {"started_at": at("18:01").isoformat(), "ended_at": at("18:40").isoformat()}
            lines = [self.workshop.line("Black E", **used)]
            self.workshop.confirm(self.print_id, lines=lines, times=times)
        else:
            self.workshop.end(UUID(self.print_id), "18:40")
            self.save(**used)

    def save(self, **used: Any) -> dict[str, Any]:
        """The form of the print. ``used``: of Black E."""
        number = self.workshop.get(self.print_id)["settlement_number"]
        lines = [self.workshop.line("Black E", **used)]

        return self.workshop.confirm(self.print_id, lines=lines, corrects=number)

    def figures(self) -> tuple[object, bool, object]:
        free = self.workshop.free("Black E")

        return free.net_g, free.is_upper_bound, free.new_plates_g


type Way = Callable[[Case], None]


def change_undone(case: Case) -> None:
    changed = case.save(grams="25", part_after_unknown=True)
    assert case.workshop.undo(changed["undo_id"]).status_code == 200


def put_back(case: Case) -> None:
    assert case.workshop.send(case.print_id, "remove").status_code == 200
    version = case.workshop.get(case.print_id)["version"]
    assert case.workshop.send(case.print_id, "put-back", version=version).status_code == 200


def other_times(case: Case) -> None:
    times = {"started_at": at("18:00").isoformat(), "ended_at": at("18:41").isoformat()}
    assert case.workshop.send(case.print_id, "confirm", times=times).status_code == 200


def merge_undone(case: Case) -> None:
    other = case.workshop.log(name="Clip", started_at="18:02", ended_at="18:39")
    merged = case.workshop.merge(other["id"], case.print_id, keep_result=case.print_id)
    assert case.workshop.undo(merged["undo_id"]).status_code == 200
    assert case.workshop.send(other["id"], "remove").status_code == 200


def move_undone(case: Case) -> None:
    """To another spool, as after a late swap, and back."""
    print_id = UUID(case.print_id)

    with case.workshop.factory.begin() as session:
        moved = filament.move_late_swap(
            session,
            OWNER,
            LateSwapRequest(
                to_spool_id=case.workshop.spools["Black C"],
                moves=[
                    LateSwapMove(
                        attempt_id=print_id,
                        settlement_number=case.workshop.get(print_id)["settlement_number"],
                        from_spool_id=case.workshop.spools["Black E"],
                    )
                ],
            ),
            "move",
        )
        assert moved.moved == [print_id]
        filament.undo(session, OWNER, moved.event_ids)


def booked_once(case: Case) -> None:
    """Nothing is booked again."""


WAYS = [
    (booked_once, False),
    (booked_once, True),
    (change_undone, False),
    (change_undone, True),
    (put_back, True),
    (other_times, True),
    (merge_undone, False),
    (move_undone, False),
]


@pytest.mark.parametrize(
    ("way", "is_by_hand"),
    WAYS,
    ids=[f"{way.__name__}-{'by hand' if by_hand else 'observed'}" for way, by_hand in WAYS],
)
def test_the_answer_keeps_the_weighing_that_it_was_about(
    workshop: Workshop, way: Way, is_by_hand: bool
) -> None:
    case = Case(workshop, is_by_hand=is_by_hand)
    case.weigh(490, "18:12", WeighedWhen.AFTER_START)
    second = case.weigh(482, "18:30", WeighedWhen.AFTER_START)

    case.end(**USED)
    assert case.figures() == (479, False, 479)
    workshop.undo_weighing(second)
    assert case.figures() == (487, True, 469)

    way(case)

    assert case.figures() == (487, True, 469)


@pytest.mark.parametrize(
    ("way", "is_by_hand"),
    WAYS,
    ids=[f"{way.__name__}-{'by hand' if by_hand else 'observed'}" for way, by_hand in WAYS],
)
def test_nothing_after_the_last_weighing_says_nothing_about_an_earlier_one(
    workshop: Workshop, way: Way, is_by_hand: bool
) -> None:
    """The second weighing was after the end, so 0 g came off after that one, not after the first.
    With it undone, nobody knows how much of the 21 g came off after 490 g."""
    case = Case(workshop, is_by_hand=is_by_hand)
    case.weigh(490, "18:12", WeighedWhen.AFTER_START)

    case.end(grams="21", part_after_unknown=True)
    second = case.weigh(479, "19:00", None)
    case.save(grams="21")
    assert case.figures() == (479, False, 479)
    workshop.undo_weighing(second)
    assert case.figures() == (490, True, 469)

    way(case)

    assert case.figures() == (490, True, 469)


def test_a_new_answer_is_about_the_weighing_that_its_form_shows(workshop: Workshop) -> None:
    """The same numbers, but the owner gives them in a form that asks about 490 g."""
    case = Case(workshop, is_by_hand=False)
    case.weigh(490, "18:12", WeighedWhen.AFTER_START)
    second = case.weigh(482, "18:30", WeighedWhen.AFTER_START)
    case.end(grams="20", part_after_unknown=True)
    saved = case.save(**USED)
    workshop.undo_weighing(second)
    assert workshop.undo(saved["undo_id"]).status_code == 200

    case.save(**USED)

    assert case.figures() == (487, False, 487)


@pytest.mark.parametrize("is_weighed_first", [True, False], ids=["weighed first", "booked first"])
@pytest.mark.parametrize("ended_at", ["18:40", None], ids=["later end", "unknown end"])
def test_new_times_that_put_a_weighing_in_the_print_ask_about_it(
    workshop: Workshop, ended_at: str | None, *, is_weighed_first: bool
) -> None:
    """D6, "Changed Started or Ended". The weighing came after the print of 21 g, so it had them."""
    case = Case(workshop, is_by_hand=True)
    lines = [workshop.line("Black E", "21")]
    times = {"started_at": at("18:01").isoformat(), "ended_at": at("18:20").isoformat()}

    if is_weighed_first:
        case.weigh(479, "18:30", None)

    workshop.confirm(case.print_id, lines=lines, times=times)

    if not is_weighed_first:
        case.weigh(479, "18:30", None)

    assert case.figures() == (479, False, 479)
    longer = {**times, "ended_at": None if ended_at is None else at(ended_at).isoformat()}

    refused = workshop.send(case.print_id, "confirm", times=longer)

    assert (refused.status_code, refused.json()["code"]) == (409, "weigh_in_during_print")
    assert case.figures() == (479, False, 479)

    # With the answer it is saved, and the other way round there is nothing to ask.
    number = workshop.get(case.print_id)["settlement_number"]
    answered = [workshop.line("Black E", "21", part_after_unknown=True)]
    workshop.confirm(case.print_id, lines=answered, times=longer, corrects=number)
    assert case.figures() == (479, True, 458)
    assert workshop.send(case.print_id, "confirm", times=times).status_code == 200
    assert case.figures() == (479, False, 479)


@pytest.mark.parametrize("way", [put_back, change_undone])
def test_after_it_started_counts_for_a_weighing_from_before_the_start_that_was_given(
    workshop: Workshop, way: Way
) -> None:
    """D6, routes 34 and 35. Weighed at 490 g at 18:12, "After it started", but the owner gives
    18:20 as the start. 3 g came off after the weighing and nobody knows what before: 490 - 3 = 487,
    whatever is taken back and booked again."""
    case = Case(workshop, is_by_hand=True)
    case.weigh(490, "18:12", WeighedWhen.AFTER_START)
    times = {"started_at": at("18:20").isoformat(), "ended_at": at("18:40").isoformat()}
    lines = [workshop.line("Black E", None, after_weigh_in_g="3")]
    workshop.confirm(case.print_id, lines=lines, times=times)
    assert case.figures() == (487, False, 487)

    way(case)

    assert case.figures() == (487, False, 487)


def test_an_answer_about_a_weighing_outside_the_new_times_divides_nothing(
    workshop: Workshop,
) -> None:
    """The print turns out to have ended before the second weighing. Its 3 g after that one says
    nothing about the first."""
    case = Case(workshop, is_by_hand=True)
    case.weigh(490, "18:12", WeighedWhen.AFTER_START)
    second = case.weigh(482, "18:30", WeighedWhen.AFTER_START)
    case.end(**USED)
    workshop.undo_weighing(second)
    times = {"started_at": at("18:01").isoformat(), "ended_at": at("18:25").isoformat()}

    assert workshop.send(case.print_id, "confirm", times=times).status_code == 200

    assert case.figures() == (490, True, 469)

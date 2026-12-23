"""From the parts that are still needed to the plates to print."""

from itertools import product

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from filamentry.library.contracts import PartKind
from filamentry.planner.engine.parts import (
    PartCopies,
    PartNeed,
    PartPlan,
    PlateOffer,
    SurplusCopies,
    UncoveredReason,
    choose_plates,
)
from filamentry.planner.engine.types import InvalidProblemError

from .test_planner_engine_support import PLATES

CONTENTS = {
    "01": {"clip-test": 1, "sleeve-test": 1},
    "02": {"gauge": 1},
    "03": {"rail": 2},
    "04": {"frame": 1},
    "05": {"rear-sleeve": 1},
    "06": {"hood": 1, "grille": 1},
    "07": {"rail": 2},
    "08": {"rail": 2},
    "09": {"rail": 2},
    "10": {"lower-panel": 1},
    "11": {"upper-panel": 1},
    "12": {"nut-holder": 1},
}
KINDS = {
    "clip-test": PartKind.TEST,
    "sleeve-test": PartKind.TEST,
    "gauge": PartKind.TEST,
    "nut-holder": PartKind.OPTIONAL,
}
SECONDS = {plate: seconds for plate, _, _, _, seconds in PLATES}


def offer(plate: str, contents: dict[str, int], seconds: int | None = 60) -> PlateOffer:
    return PlateOffer(plate, tuple(PartCopies(*item) for item in contents.items()), seconds)


def enclosure_plates() -> list[PlateOffer]:
    return [offer(plate, contents, SECONDS[plate]) for plate, contents in CONTENTS.items()]


def whole_enclosure() -> list[PartNeed]:
    parts = {part for contents in CONTENTS.values() for part in contents}

    return [
        PartNeed(part, 8 if part == "rail" else 1, KINDS.get(part, PartKind.NEEDED))
        for part in sorted(parts)
    ]


def runs_of(plan: PartPlan) -> dict[str, int]:
    return {item.plate_id: item.runs for item in plan.runs}


def test_the_whole_enclosure_prints_every_plate_once() -> None:
    """Eight rails come from the four plates of two, although one of them is 3 s slower."""
    assert runs_of(choose_plates(whole_enclosure(), enclosure_plates())) == dict.fromkeys(
        CONTENTS, 1
    )


def test_plates_with_the_same_parts_do_not_take_turns_when_one_is_much_slower() -> None:
    plates = [offer("quick", {"rail": 1}, 3600), offer("slow", {"rail": 1}, 18_000)]

    assert runs_of(choose_plates([PartNeed("rail", 2)], plates)) == {"quick": 2}


def test_a_failed_rail_plate_needs_one_more_run() -> None:
    plan = choose_plates([PartNeed("rail", 2)], enclosure_plates())

    assert runs_of(plan) == {"07": 1}


def test_one_part_again_uses_its_own_plate() -> None:
    assert runs_of(choose_plates([PartNeed("frame", 1)], enclosure_plates())) == {"04": 1}


def test_an_optional_part_nobody_asks_for_is_left_out() -> None:
    needs = [need for need in whole_enclosure() if need.kind is not PartKind.OPTIONAL]

    assert "12" not in runs_of(choose_plates(needs, enclosure_plates()))


def test_a_shared_plate_says_what_else_it_prints() -> None:
    plan = choose_plates([PartNeed("grille", 1)], enclosure_plates())

    assert runs_of(plan) == {"06": 1}
    assert plan.surplus == (SurplusCopies("hood", 1, ("06",)),)


def test_only_needed_parts_keep_a_project_open() -> None:
    extras = [PartNeed("gauge", 1, PartKind.TEST), PartNeed("nut-holder", 1, PartKind.OPTIONAL)]

    assert not choose_plates(extras, enclosure_plates()).keeps_project_open
    assert choose_plates([*extras, PartNeed("frame", 1)], []).open_revision_ids == ("frame",)


def test_plates_that_cannot_be_used_are_named() -> None:
    old = PlateOffer("old", (PartCopies("a", 1),), 60, holds_older_version=True)
    unknown = PlateOffer("unknown", (), 60, contents_known=False)

    [by_version] = choose_plates([PartNeed("a", 1)], [old, unknown]).uncovered
    [by_contents] = choose_plates([PartNeed("b", 2)], [old, unknown]).uncovered
    [by_nothing] = choose_plates([PartNeed("b", 2)], [old]).uncovered

    assert (by_version.reason, by_version.plate_ids) == (UncoveredReason.OLDER_VERSION, ("old",))
    assert (by_contents.reason, by_contents.plate_ids) == (
        UncoveredReason.CONTENTS_NOT_SET,
        ("unknown",),
    )
    assert (by_nothing.reason, by_nothing.copies) == (UncoveredReason.NO_PLATE, 2)

    allowed = PlateOffer("old", old.contents, 60, True, True, older_version_allowed=True)
    assert runs_of(choose_plates([PartNeed("a", 1)], [allowed])) == {"old": 1}


def test_a_plate_with_a_known_time_wins_from_one_without() -> None:
    plates = [offer("a", {"part": 1}, None), offer("b", {"part": 1}, 90_000)]

    assert runs_of(choose_plates([PartNeed("part", 1)], plates)) == {"b": 1}


def test_large_numbers_still_give_a_valid_choice() -> None:
    needs = [PartNeed("a", 400), PartNeed("b", 300), PartNeed("c", 1)]
    plates = [offer("ab", {"a": 3, "b": 2}), offer("a", {"a": 1}), offer("bc", {"b": 5, "c": 1})]
    plan = choose_plates(needs, plates, max_states=50)
    runs = runs_of(plan)

    assert not plan.exact
    assert 3 * runs.get("ab", 0) + runs.get("a", 0) >= 400
    assert 2 * runs.get("ab", 0) + 5 * runs.get("bc", 0) >= 300


def test_the_same_need_twice_is_refused() -> None:
    with pytest.raises(InvalidProblemError):
        choose_plates([PartNeed("a", 1), PartNeed("a", 2)], [])


_copies = st.integers(0, 3)


@given(
    needed=st.tuples(_copies, _copies),
    plates=st.lists(
        st.tuples(st.integers(0, 2), st.integers(0, 2), st.integers(1, 5)), min_size=1, max_size=3
    ),
)
@settings(max_examples=150, deadline=None)
def test_the_choice_is_the_best_of_all(
    needed: tuple[int, int], plates: list[tuple[int, int, int]]
) -> None:
    offers = [offer(str(n), {"a": a, "b": b}, time) for n, (a, b, time) in enumerate(plates)]
    plan = choose_plates([PartNeed("a", needed[0]), PartNeed("b", needed[1])], offers)
    runs = runs_of(plan)

    # Parts no plate has are reported and asked of nobody.
    goal = [
        copies if any(plate[part] for plate in plates) else 0 for part, copies in enumerate(needed)
    ]

    def cost(counts: tuple[int, ...]) -> tuple[int, int] | None:
        made = [
            sum(n * plate[part] for n, plate in zip(counts, plates, strict=True)) for part in (0, 1)
        ]

        if any(have < want for have, want in zip(made, goal, strict=True)):
            return None

        seconds = sum(n * plate[2] for n, plate in zip(counts, plates, strict=True))
        return (sum(made) - sum(goal), seconds)

    every_count = product(range(4), repeat=len(plates))
    best = min(value for counts in every_count if (value := cost(counts)) is not None)

    assert cost(tuple(runs.get(str(n), 0) for n in range(len(plates)))) == best
    assert sum(item.copies for item in plan.surplus) == best[0]

"""Whether the filament is enough for one print (D2, "Print again")."""

from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy.orm import Session

from filamentry.imports.contracts import FilamentChoice
from filamentry.planner import service as planner
from filamentry.planner.print_check import (
    ChangeKind,
    CheckedLine,
    ChoiceGroup,
    Doubt,
    LineToCheck,
    LineVerdict,
    PrintToCheck,
    PrintVerdict,
)
from tests.filament_scene import Scene, empty_scene, enclosure_scene, follow

pytestmark = pytest.mark.postgres

BLACK = FilamentChoice("PETG", "Black")
WHITE = FilamentChoice("PETG", "White")
PLATE, SECOND = uuid4(), uuid4()


def line(
    grams: str | None,
    filament: FilamentChoice = BLACK,
    *,
    plate_id: UUID = PLATE,
    channel: int = 1,
    spool_id: UUID | None = None,
) -> LineToCheck:
    known = None if grams is None else Decimal(grams)

    return LineToCheck(plate_id, channel, filament, known, spool_id=spool_id)


def check(scene: Scene, *lines: LineToCheck, last: str | None = None, **more: Any) -> PrintVerdict:
    last_ids = (scene.spools[last],) if last else ()

    return planner.check_print(
        scene.session, PrintToCheck(lines=lines, last_spool_ids=last_ids, **more)
    )


def only(verdict: PrintVerdict) -> CheckedLine:
    [found] = verdict.lines

    return found


@pytest.fixture
def scene(session: Session, monkeypatch: pytest.MonkeyPatch) -> Scene:
    """Black A has 18 g free, Black B 8 g, Black C 14 g and White 19 g."""
    follow(monkeypatch)

    return enclosure_scene(session)


def test_one_copy_needs_the_spare_too(scene: Scene) -> None:
    """C5: 13.10 g needs 18 g, exactly what is free on Black A."""
    found = only(check(scene, line("13.10")))

    assert (found.need_g, found.verdict) == (Decimal(18), LineVerdict.TIGHT)
    assert [one.spool.label for one in found.spools] == ["Black A"]
    assert found.spools[0].left_g == 0


def test_the_least_that_is_enough_goes_first_after_the_last_one(scene: Scene) -> None:
    scene.add("Black D", 200)
    scene.add("Black E", 100)

    assert only(check(scene, line("20"))).spools[0].spool.label == "Black E"
    assert only(check(scene, line("20"), last="Black D")).spools[0].spool.label == "Black D"
    # The last one doesn't have enough any more.
    assert only(check(scene, line("20"), last="Black A")).spools[0].spool.label == "Black E"


def test_a_spool_in_use_says_so_and_names_the_best_other_one(scene: Scene) -> None:
    """C4: one copy at 12.7 g needs 17 g while the label prints from Black A."""
    scene.start_print("Two-tone label", 1, 2)
    verdict = check(scene, line("12.7"), last="Black A")
    found = only(verdict)

    assert (found.need_g, found.verdict, found.short_g) == (
        Decimal(17),
        LineVerdict.IN_USE,
        None,
    )
    assert found.spools[0].spool.label == "Black A"
    # What is free on it isn't said.
    assert found.spools[0].free_g is None
    assert found.spools[0].used_by is not None
    assert found.better_spool is not None
    assert found.better_spool.label == "Black C"
    assert not verdict.fits


def test_two_copies_are_short_with_changes_that_help(scene: Scene) -> None:
    """C4: 3 g short on Black C, while Black A is in use."""
    scene.start_print("Two-tone label", 1, 2)
    verdict = check(scene, line("12.7"), copies=2)
    found = only(verdict)

    assert (found.verdict, found.short_g) == (LineVerdict.TOO_LITTLE, Decimal(3))
    assert found.spools[0].spool.label == "Black C"
    assert verdict.copies_fitting == 0
    assert [(one.kind, one.copies, one.may_fit) for one in verdict.changes] == [
        (ChangeKind.FEWER_COPIES, 1, True)
    ]
    assert verdict.add_spool_g == Decimal(17)


def test_some_of_the_copies_fit(scene: Scene) -> None:
    verdict = check(scene, line("12.7"), copies=2)

    # Black A has 18 g for the first copy, and Black C is 3 g short for the second.
    assert verdict.copies_fitting == 1
    assert only(verdict).short_g == Decimal(3)
    assert [one.kind for one in verdict.changes] == [
        ChangeKind.FEWER_COPIES,
        ChangeKind.WEIGH_SPOOL,
    ]


def test_copies_are_divided_over_spools_and_never_added_up(scene: Scene) -> None:
    scene.add("Black D", 17)
    verdict = check(scene, line("12.7"), copies=2)

    assert verdict.fits
    assert sorted(one.spool.label for one in only(verdict).spools) == ["Black A", "Black D"]
    assert {copy for _, _, copy in verdict.spool_of} == {1, 2}


def test_plates_share_a_spool(scene: Scene) -> None:
    """C21: unticking plate 2 makes it fit."""
    verdict = check(
        scene,
        line("12.50"),
        line("15", plate_id=SECOND),
        line("5", WHITE, plate_id=SECOND, channel=2),
    )

    assert [(one.need_g, one.verdict) for one in verdict.lines] == [
        (Decimal(17), LineVerdict.TIGHT),
        (Decimal(20), LineVerdict.TOO_LITTLE),
        (Decimal(9), LineVerdict.ENOUGH),
    ]
    assert verdict.plates_fitting == (PLATE,)
    assert ChangeKind.FEWER_PLATES in [one.kind for one in verdict.changes]


def test_a_chosen_spool_stays_on_the_line(scene: Scene) -> None:
    scene.add("Black E", 300)
    scene.add("Black N", None)
    black_c, never = scene.spools["Black C"], scene.spools["Black N"]

    short = check(scene, line("24.5", spool_id=black_c))
    assert (only(short).verdict, only(short).short_g) == (LineVerdict.TOO_LITTLE, Decimal(16))
    assert only(short).spools[0].spool.label == "Black C"
    assert [one.spool.label for one in short.changes if one.spool] == ["Black E"]

    unknown = only(check(scene, line("24.5", spool_id=never)))
    assert (unknown.verdict, unknown.short_g) == (LineVerdict.NEVER_WEIGHED, None)
    assert only(check(scene, line("5", spool_id=uuid4()))).verdict is LineVerdict.SPOOL_GONE


def test_a_guess_is_only_probably_enough(session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    follow(monkeypatch)
    scene = empty_scene(session)
    scene.add("Black R", 500, rough=True)
    found = only(check(scene, line("20")))

    assert (found.verdict, found.doubts) == (LineVerdict.PROBABLY_ENOUGH, (Doubt.ROUGH_WEIGHT,))


def test_unknown_grams_say_nothing_about_enough(scene: Scene) -> None:
    verdict = check(scene, line(None))
    found = only(verdict)

    assert (found.need_g, found.verdict, found.spools) == (None, LineVerdict.GRAMS_UNKNOWN, ())
    assert (verdict.copies_fitting, verdict.changes, verdict.fits) == (None, (), False)


def test_nothing_is_chosen_for_something_never_sliced(scene: Scene) -> None:
    verdict = check(scene, line("5"), chooses_spools=False)

    assert only(verdict).verdict is LineVerdict.NO_SPOOL_CHOSEN


def test_the_list_has_the_groups_of_the_design(scene: Scene) -> None:
    scene.add("Black E", 100)
    scene.add("Black N", None)
    scene.add("Orange 1", 500, material="PLA")
    scene.start_print("Two-tone label", 1)
    [options] = check(scene, line("12.7")).options

    assert [(one.spool.label, one.group) for one in options.options] == [
        ("Black E", ChoiceGroup.ENOUGH),
        ("Black A", ChoiceGroup.IN_USE),
        ("White", ChoiceGroup.ANOTHER_COLOUR),
        ("Orange 1", ChoiceGroup.ANOTHER_MATERIAL),
        ("Black B", ChoiceGroup.TOO_LITTLE),
        ("Black C", ChoiceGroup.TOO_LITTLE),
        ("Black N", ChoiceGroup.NEVER_WEIGHED),
    ]


def test_sample_spools_are_not_there_for_an_own_print(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """C55."""
    follow(monkeypatch)
    scene = empty_scene(session)
    scene.add("Black S", 500, is_sample=True)
    verdict = check(scene, line("12.7"), for_sample=True)

    assert verdict.options[0].options == ()
    assert verdict.has_only_sample_spools
    assert only(verdict).verdict is LineVerdict.NO_SUCH_SPOOL

    scene.add("Black O", 200, is_sample=False)
    assert check(scene, line("12.7")).fits

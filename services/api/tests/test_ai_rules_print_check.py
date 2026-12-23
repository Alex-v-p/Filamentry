"""The title of "Is something wrong with this print?": one test per board, in D8's order."""

from dataclasses import replace
from datetime import UTC, datetime

import pytest

from filamentry.ai.print_check_rules import (
    CameraFacts,
    Handling,
    PossibleProblem,
    PrintCheckFacts,
    PrintCheckTitle,
    PrinterSays,
    print_check,
)


def at(clock: str) -> datetime:
    return datetime.fromisoformat(f"2026-01-15T{clock}").replace(tzinfo=UTC)


NOW = at("18:31:35")

# A print that goes on, with everything of a few seconds ago and nothing seen.
QUIET = PrintCheckFacts(
    now=NOW,
    is_printer_connected=True,
    printer_says=PrinterSays.PRINTING,
    last_status_at=at("18:31:27"),
    camera=CameraFacts(
        newest_picture_at=at("18:31:30"),
        is_frozen=False,
        checked=58,
        last_checked_at=at("18:31:30"),
        reached_without_alert=0,
    ),
)

STRANDS = PossibleProblem("loose_strands", at("18:31:30"), Handling.OPEN, is_in_newest_check=True)
CORNER = PossibleProblem("lifted_corner", at("18:11"), Handling.OPEN, is_in_newest_check=False)


def with_camera(facts: PrintCheckFacts, **changes: object) -> PrintCheckFacts:
    return replace(facts, camera=replace(facts.camera, **changes))  # type: ignore[arg-type]


NO_PICTURE = with_camera(QUIET, newest_picture_at=None, checked=0, last_checked_at=None)
SILENT = replace(QUIET, last_status_at=at("18:21"))

BOARDS = [
    (replace(QUIET, is_printer_connected=False), PrintCheckTitle.NO_PRINTER),
    (replace(QUIET, printer_says=PrinterSays.FAILED), PrintCheckTitle.PRINTER_FAILURE),
    (replace(QUIET, printer_says=PrinterSays.IDLE), PrintCheckTitle.NOTHING_PRINTING),
    (with_camera(SILENT, newest_picture_at=at("18:30:00")), PrintCheckTitle.NO_CONTACT),
    (replace(QUIET, printer_says=PrinterSays.PAUSED), PrintCheckTitle.PAUSED),
    (replace(QUIET, problems=(STRANDS,)), PrintCheckTitle.POSSIBLE_PROBLEM),
    (replace(SILENT, problems=(CORNER,)), PrintCheckTitle.POSSIBLE_PROBLEM),
    (SILENT, PrintCheckTitle.ONLY_CAMERA),
    (NO_PICTURE, PrintCheckTitle.NO_PICTURE),
    (with_camera(QUIET, newest_picture_at=at("18:25:35")), PrintCheckTitle.OLD_PICTURE),
    (with_camera(QUIET, is_frozen=True), PrintCheckTitle.OLD_PICTURE),
    (with_camera(QUIET, checked=0, last_checked_at=None), PrintCheckTitle.NOT_CHECKED),
    (with_camera(QUIET, last_checked_at=at("18:24")), PrintCheckTitle.CHECKING_STOPPED),
    (with_camera(QUIET, reached_without_alert=1), PrintCheckTitle.SOMETHING_SEEN),
    (QUIET, PrintCheckTitle.NOTHING_SEEN),
]


@pytest.mark.parametrize(("facts", "title"), BOARDS)
def test_every_title(facts: PrintCheckFacts, title: PrintCheckTitle) -> None:
    assert print_check(facts).title is title


def test_the_first_that_applies_is_the_title() -> None:
    """Everything is wrong at once; each step takes the first reason away."""
    facts = replace(
        with_camera(NO_PICTURE, reached_without_alert=1),
        is_printer_connected=False,
        printer_says=PrinterSays.FAILED,
        problems=(STRANDS,),
    )
    titles = [print_check(facts).title]

    for change in (
        {"is_printer_connected": True},
        {"printer_says": PrinterSays.IDLE},
        {"printer_says": PrinterSays.PAUSED, "last_status_at": at("18:21")},
        {"last_status_at": NOW},
        {"printer_says": PrinterSays.PRINTING},
        {"problems": (), "last_status_at": at("18:21"), "camera": QUIET.camera},
        {"last_status_at": NOW, "camera": facts.camera},
    ):
        facts = replace(facts, **change)
        titles.append(print_check(facts).title)

    assert titles == [
        PrintCheckTitle.NO_PRINTER,
        PrintCheckTitle.PRINTER_FAILURE,
        PrintCheckTitle.NOTHING_PRINTING,
        PrintCheckTitle.NO_CONTACT,
        PrintCheckTitle.PAUSED,
        PrintCheckTitle.POSSIBLE_PROBLEM,
        PrintCheckTitle.ONLY_CAMERA,
        PrintCheckTitle.NO_PICTURE,
    ]


def test_criterion_13_the_recording() -> None:
    step_7 = replace(QUIET, problems=(CORNER, STRANDS))
    answer = print_check(step_7)

    assert answer.title is PrintCheckTitle.POSSIBLE_PROBLEM
    assert answer.open_problems == (STRANDS, CORNER)

    step_8 = replace(step_7, now=at("18:33"), last_status_at=at("18:31:30"))

    assert print_check(step_8).title is PrintCheckTitle.NO_CONTACT
    assert print_check(step_8).open_problems == (STRANDS, CORNER)

    step_9 = replace(
        step_7, now=at("18:36:20"), last_status_at=at("18:36"), printer_says=PrinterSays.FAILED
    )

    assert print_check(step_9).title is PrintCheckTitle.PRINTER_FAILURE
    assert print_check(step_9).open_problems == (STRANDS, CORNER)


def test_criterion_21_a_new_picture_that_nobody_checked_is_not_enough() -> None:
    answer = print_check(with_camera(QUIET, last_checked_at=at("18:24")))

    assert answer.title is PrintCheckTitle.CHECKING_STOPPED
    assert answer.not_checked_since == at("18:24")


def test_criterion_22_status_lost_at_step_5() -> None:
    step_5 = replace(
        with_camera(QUIET, newest_picture_at=at("18:26"), last_checked_at=at("18:26")),
        now=at("18:26:05"),
        last_status_at=at("18:21"),
        problems=(CORNER,),
    )
    answer = print_check(step_5)

    assert answer.title is PrintCheckTitle.POSSIBLE_PROBLEM
    assert not answer.is_status_fresh
    assert not answer.may_say_nothing_unusual

    answered = print_check(
        replace(step_5, problems=(replace(CORNER, handling=Handling.LOOKS_FINE),))
    )

    assert answered.title is PrintCheckTitle.ONLY_CAMERA
    assert [problem.kind for problem in answered.earlier_problems] == ["lifted_corner"]
    assert not answered.may_say_nothing_unusual


@pytest.mark.parametrize(
    "state", [PrinterSays.NOT_WATCHING, PrinterSays.CONNECTING, PrinterSays.UNKNOWN]
)
def test_criterion_33_without_a_known_state(state: PrinterSays) -> None:
    without_picture = replace(NO_PICTURE, printer_says=state, last_status_at=at("18:21"))

    assert print_check(without_picture).title is PrintCheckTitle.PRINTER_UNKNOWN
    assert (
        print_check(replace(without_picture, is_printer_connected=False)).title
        is PrintCheckTitle.NO_PRINTER
    )

    with_picture = replace(QUIET, printer_says=state)

    assert print_check(with_picture).title is PrintCheckTitle.ONLY_CAMERA


@pytest.mark.parametrize("state", [PrinterSays.FAILED, PrinterSays.IDLE, PrinterSays.PAUSED])
def test_an_old_report_of_the_printer_is_no_present_state(state: PrinterSays) -> None:
    fresh = replace(QUIET, printer_says=state, last_status_at=at("18:31:05"))
    old = replace(fresh, last_status_at=at("18:31:04"))

    assert print_check(fresh).title is not PrintCheckTitle.ONLY_CAMERA
    assert print_check(old).title is PrintCheckTitle.ONLY_CAMERA


def test_pictures_and_checks_count_for_60_seconds() -> None:
    limit = with_camera(QUIET, newest_picture_at=at("18:30:35"), last_checked_at=at("18:30:35"))
    unchecked = with_camera(limit, last_checked_at=at("18:30:34"))
    old = with_camera(limit, newest_picture_at=at("18:30:34"))

    assert print_check(limit).title is PrintCheckTitle.NOTHING_SEEN
    assert print_check(unchecked).title is PrintCheckTitle.CHECKING_STOPPED
    assert print_check(old).title is PrintCheckTitle.OLD_PICTURE


@pytest.mark.parametrize("handling", [Handling.SAW_IT_TOO, Handling.MARKED_AS_SEEN])
def test_a_handled_problem_that_is_still_there_keeps_the_title(handling: Handling) -> None:
    still_there = replace(QUIET, problems=(replace(STRANDS, handling=handling),))
    gone = replace(QUIET, problems=(replace(CORNER, handling=handling),))

    assert print_check(still_there).title is PrintCheckTitle.POSSIBLE_PROBLEM
    assert print_check(gone).title is PrintCheckTitle.NOTHING_NEW
    assert print_check(gone).nothing_new_since == at("18:11")


def test_a_problem_that_looks_fine_is_only_named_as_earlier() -> None:
    fine = replace(QUIET, problems=(replace(STRANDS, handling=Handling.LOOKS_FINE),))
    answer = print_check(fine)

    assert answer.title is PrintCheckTitle.NOTHING_NEW
    assert answer.open_problems == ()
    assert not answer.may_say_nothing_unusual


ENDED = replace(
    with_camera(QUIET, newest_picture_at=None),
    now=at("23:00"),
    printer_says=PrinterSays.IDLE,
    last_status_at=at("22:59:55"),
    is_about_ended_print=True,
)


@pytest.mark.parametrize(
    ("facts", "title"),
    [
        (replace(ENDED, ended_print_failed=True), PrintCheckTitle.PRINTER_FAILURE),
        (replace(ENDED, problems=(CORNER,)), PrintCheckTitle.POSSIBLE_PROBLEM),
        (with_camera(ENDED, checked=0, last_checked_at=None), PrintCheckTitle.NO_PICTURE),
        (
            with_camera(ENDED, checked=0, last_checked_at=None, newest_picture_at=at("19:00")),
            PrintCheckTitle.NOT_CHECKED,
        ),
        (with_camera(ENDED, reached_without_alert=1), PrintCheckTitle.SOMETHING_SEEN),
        (ENDED, PrintCheckTitle.NOTHING_SEEN),
        (replace(ENDED, is_printer_connected=False), PrintCheckTitle.NOTHING_SEEN),
    ],
)
def test_a_print_that_ended_is_judged_on_its_own(
    facts: PrintCheckFacts, title: PrintCheckTitle
) -> None:
    assert print_check(facts).title is title

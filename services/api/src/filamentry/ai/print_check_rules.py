"""The answer to "Is something wrong with this print?" (D8, boards E42 and E43). No I/O.

The first title that applies counts. Nothing here ever says that nothing is wrong: what the camera
saw, what the printer reports and what nobody knows stay apart.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

STATUS_FRESH_FOR = timedelta(seconds=30)
PICTURE_FRESH_FOR = timedelta(seconds=60)
CHECK_FRESH_FOR = timedelta(seconds=60)


class PrinterSays(StrEnum):
    """The state in the last status, or why there is none."""

    PRINTING = "printing"  # preparing counts as printing
    PAUSED = "paused"  # or waiting for the owner
    FAILED = "failed"
    IDLE = "idle"  # also finished or cancelled: nothing is printing
    UNKNOWN = "unknown"
    CONNECTING = "connecting"
    NOT_WATCHING = "not_watching"


class Handling(StrEnum):
    """What the owner did with the alert of a possible problem."""

    OPEN = "open"
    MARKED_AS_SEEN = "marked_as_seen"  # without an answer
    SAW_IT_TOO = "saw_it_too"
    LOOKS_FINE = "looks_fine"


@dataclass(frozen=True)
class PossibleProblem:
    kind: str
    last_seen_at: datetime  # its newest picture
    handling: Handling
    is_in_newest_check: bool  # the newest checked picture still shows it


@dataclass(frozen=True)
class CameraFacts:
    """Pictures and checks of this print. All times are on the clock of its printer."""

    newest_picture_at: datetime | None  # None: there never was one during this print
    is_frozen: bool  # the same picture for 30 seconds
    # From ``coverage_rules``.
    checked: int
    last_checked_at: datetime | None
    reached_without_alert: int


@dataclass(frozen=True)
class PrintCheckFacts:
    now: datetime
    is_printer_connected: bool  # False only with the source Off
    printer_says: PrinterSays
    last_status_at: datetime | None
    camera: CameraFacts
    problems: Sequence[PossibleProblem] = ()
    # Asked about a print that is over, on its own page.
    is_about_ended_print: bool = False
    ended_print_failed: bool = False  # by the report of the printer


class PrintCheckTitle(StrEnum):
    NO_PRINTER = "no_printer"  # E43.14
    PRINTER_FAILURE = "printer_failure"  # E43.1
    NOTHING_PRINTING = "nothing_printing"  # E43.9
    NO_CONTACT = "no_contact"  # E43.7
    PRINTER_UNKNOWN = "printer_unknown"  # "I can't tell what the printer does"
    PAUSED = "paused"  # E43.2
    POSSIBLE_PROBLEM = "possible_problem"  # E42, E43.12
    ONLY_CAMERA = "only_camera"  # E43.8
    NO_PICTURE = "no_picture"  # E43.6
    OLD_PICTURE = "old_picture"  # E43.5
    NOT_CHECKED = "not_checked"  # E43.4
    CHECKING_STOPPED = "checking_stopped"  # E43.10
    SOMETHING_SEEN = "something_seen"  # E43.13
    NOTHING_NEW = "nothing_new"  # E43.3 after a problem that was handled
    NOTHING_SEEN = "nothing_seen"  # E43.3, and E43.11 for a print that ended


@dataclass(frozen=True)
class PrintCheck:
    title: PrintCheckTitle
    # Named first in every answer, newest first, also under a title that goes before E42.
    open_problems: tuple[PossibleProblem, ...]
    # Named after what was checked: "Earlier: a possible lifted corner at 18:11, ..."
    earlier_problems: tuple[PossibleProblem, ...]
    # False: only "At 18:21 the printer reported printing", never "reports no error and goes on".
    is_status_fresh: bool
    # "The camera saw nothing unusual": no picture of this print reached the limit.
    may_say_nothing_unusual: bool
    nothing_new_since: datetime | None  # only with that title
    not_checked_since: datetime | None  # only when checking stopped


def print_check(facts: PrintCheckFacts) -> PrintCheck:
    newest_first = sorted(facts.problems, key=lambda problem: problem.last_seen_at, reverse=True)
    still_open = tuple(problem for problem in newest_first if problem.handling is Handling.OPEN)
    earlier = tuple(problem for problem in newest_first if problem.handling is not Handling.OPEN)

    title = _title_of_ended_print(facts) if facts.is_about_ended_print else _title(facts)
    camera = facts.camera

    return PrintCheck(
        title=title,
        open_problems=still_open,
        earlier_problems=earlier,
        is_status_fresh=_is_status_fresh(facts),
        may_say_nothing_unusual=(
            camera.checked > 0 and not camera.reached_without_alert and not facts.problems
        ),
        nothing_new_since=(
            earlier[0].last_seen_at if title is PrintCheckTitle.NOTHING_NEW else None
        ),
        not_checked_since=(
            camera.last_checked_at if title is PrintCheckTitle.CHECKING_STOPPED else None
        ),
    )


def _title(facts: PrintCheckFacts) -> PrintCheckTitle:
    """In the order of D8, "The first one that applies is the title"."""
    if not facts.is_printer_connected:
        return PrintCheckTitle.NO_PRINTER

    is_status_fresh = _is_status_fresh(facts)
    has_picture = _has_current_picture(facts)

    if is_status_fresh and facts.printer_says is PrinterSays.FAILED:
        return PrintCheckTitle.PRINTER_FAILURE

    if is_status_fresh and facts.printer_says is PrinterSays.IDLE:
        return PrintCheckTitle.NOTHING_PRINTING

    if not has_picture and _is_state_unknown(facts):
        return PrintCheckTitle.PRINTER_UNKNOWN

    if not has_picture and not is_status_fresh:
        return PrintCheckTitle.NO_CONTACT

    if is_status_fresh and facts.printer_says is PrinterSays.PAUSED:
        return PrintCheckTitle.PAUSED

    if _needs_a_look(facts.problems):
        return PrintCheckTitle.POSSIBLE_PROBLEM

    if not is_status_fresh or _is_state_unknown(facts):
        return PrintCheckTitle.ONLY_CAMERA

    if not _ever_had_picture(facts.camera):
        return PrintCheckTitle.NO_PICTURE

    if not has_picture:
        return PrintCheckTitle.OLD_PICTURE

    if facts.camera.checked == 0:
        return PrintCheckTitle.NOT_CHECKED

    if not _is_recent(facts.camera.last_checked_at, facts.now, CHECK_FRESH_FOR):
        return PrintCheckTitle.CHECKING_STOPPED

    return _title_of_checked_pictures(facts)


def _title_of_ended_print(facts: PrintCheckFacts) -> PrintCheckTitle:
    """The present state of the printer and the age of pictures say nothing about this print."""
    if facts.ended_print_failed:
        return PrintCheckTitle.PRINTER_FAILURE

    if _needs_a_look(facts.problems):
        return PrintCheckTitle.POSSIBLE_PROBLEM

    if not _ever_had_picture(facts.camera):
        return PrintCheckTitle.NO_PICTURE

    if facts.camera.checked == 0:
        return PrintCheckTitle.NOT_CHECKED

    return _title_of_checked_pictures(facts)


def _title_of_checked_pictures(facts: PrintCheckFacts) -> PrintCheckTitle:
    if facts.camera.reached_without_alert:
        return PrintCheckTitle.SOMETHING_SEEN

    return PrintCheckTitle.NOTHING_NEW if facts.problems else PrintCheckTitle.NOTHING_SEEN


def _needs_a_look(problems: Sequence[PossibleProblem]) -> bool:
    """An open problem, or a handled one that is still there and wasn't called fine."""
    return any(
        problem.handling is Handling.OPEN
        or (problem.is_in_newest_check and problem.handling is not Handling.LOOKS_FINE)
        for problem in problems
    )


def _is_state_unknown(facts: PrintCheckFacts) -> bool:
    return facts.printer_says in (
        PrinterSays.UNKNOWN,
        PrinterSays.CONNECTING,
        PrinterSays.NOT_WATCHING,
    )


def _is_status_fresh(facts: PrintCheckFacts) -> bool:
    return _is_recent(facts.last_status_at, facts.now, STATUS_FRESH_FOR)


def _has_current_picture(facts: PrintCheckFacts) -> bool:
    camera = facts.camera

    return not camera.is_frozen and _is_recent(
        camera.newest_picture_at, facts.now, PICTURE_FRESH_FOR
    )


def _ever_had_picture(camera: CameraFacts) -> bool:
    """Pictures are deleted after a while, but a check proves that there was one."""
    return camera.newest_picture_at is not None or camera.checked > 0


def _is_recent(moment: datetime | None, now: datetime, limit: timedelta) -> bool:
    return moment is not None and now - moment <= limit

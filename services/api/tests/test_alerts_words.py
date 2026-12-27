"""The titles and texts of alerts, by the words of D7 ("Kinds", C1, C19 and C39)."""

from datetime import datetime, timedelta
from typing import Any

import pytest

from filamentry.alerts.contracts import AlertCode, AlertFacts, AlertNames, Stretch
from filamentry.alerts.words import words
from tests.test_alerts_support import at

NOBODY = AlertNames()
LABEL = AlertNames(print="Two-tone label")


def _facts(code: AlertCode, *stretches: tuple[float, float | None], **more: Any) -> AlertFacts:
    values: dict[str, Any] = {
        "code": code,
        "evidence": {},
        "stretches": tuple(
            Stretch(at(began), None if ended is None else at(ended)) for began, ended in stretches
        ),
        "first_seen_at": at(0),
        "last_seen_at": at(0),
        "seen_in": 1,
        "is_closed": False,
        "closed_by": None,
        "not_watched_from": None,
        "is_scripted": False,
        "has_print": True,
    }

    return AlertFacts(**(values | more))


def _iso(minute: float) -> str:
    return at(minute).isoformat()


# At minute 0 it is 18:00 in the time zone of the app.
@pytest.mark.parametrize(
    ("facts", "title", "text"),
    [
        (
            _facts(AlertCode.CAMERA_LOST, (16, None)),
            "No camera picture",
            "Since 18:16. The print isn't checked now.",
        ),
        (
            _facts(AlertCode.CAMERA_LOST, (16, 26), (31, None)),
            "No camera picture",
            "Lost twice, now since 18:31. The print isn't checked now.",
        ),
        (
            _facts(AlertCode.CAMERA_LOST, (16, 26), is_closed=True, closed_by="problem"),
            "No camera picture for 10 min",
            "From 18:16 to 18:26. The print wasn't checked in that time.",
        ),
        (
            # A print that started after the picture was lost.
            _facts(
                AlertCode.CAMERA_LOST,
                (16, None),
                has_print=False,
                evidence={"is_printing": True},
            ),
            "No camera picture",
            "Since 18:16. The print isn't checked now.",
        ),
        (
            # The print of the outage has ended, and the picture is still gone.
            _facts(AlertCode.CAMERA_LOST, (16, None), evidence={"is_printing": False}),
            "No camera picture",
            "Since 18:16.",
        ),
        (
            # Nobody looked whether something printed: never "nothing".
            _facts(
                AlertCode.CAMERA_LOST,
                (16, 26),
                has_print=False,
                is_closed=True,
                closed_by="problem",
            ),
            "No camera picture for 10 min",
            "From 18:16 to 18:26. Whether something was printing is unknown.",
        ),
        (
            _facts(
                AlertCode.CAMERA_LOST,
                (21, None),
                is_closed=True,
                closed_by="monitoring_paused",
                not_watched_from=at(40),
            ),
            "No camera picture",
            "Since 18:21. Not watched from 18:40, so when it came back is unknown.",
        ),
        (
            _facts(
                AlertCode.STATUS_LOST,
                (21, None),
                is_closed=True,
                closed_by="no_longer_watched",
                not_watched_from=at(40),
            ),
            "No printer status",
            "Closed because Filamentry stopped watching this printer. "
            "Whether the status came back is unknown.",
        ),
        (
            _facts(AlertCode.STATUS_LOST, (21, None)),
            "No printer status",
            "Since 18:21. What the printer does now is unknown.",
        ),
        (
            _facts(AlertCode.PRINTER_PAUSED, (24, None), evidence={"progress_pct": 36}),
            "Printer needs you",
            "At 36 %, since 18:24. Look at the printer's own screen.",
        ),
        (
            _facts(
                AlertCode.PRINTER_PAUSED,
                (24, 36),
                is_closed=True,
                closed_by="problem",
                evidence={"went_on": True},
            ),
            "The printer was paused for 12 min",
            "From 18:24 to 18:36, then it went on.",
        ),
        (
            _facts(
                AlertCode.NOZZLE_DROPPED, (21, None), evidence={"nozzle_c": 205, "before_c": 235}
            ),
            "Nozzle dropped 30 °C, to 205 °C",
            "It was 235 °C before. The cause is unknown.",
        ),
    ],
)
def test_the_words_of_what_the_printer_and_camera_did(
    facts: AlertFacts, title: str, text: str
) -> None:
    assert words(facts, NOBODY) == (title, text)


@pytest.mark.parametrize(
    ("code", "evidence", "title", "text"),
    [
        (
            AlertCode.PRINT_FAILED,
            {"progress_pct": 51, "seen_at": _iso(36), "last_printing_at": _iso(36)},
            "Two-tone label failed at 51 %",
            "The printer reported it. How much filament it used is unknown.",
        ),
        (
            AlertCode.PRINT_FINISHED,
            {"duration_s": 1800},
            "Two-tone label finished",
            "It took 30 min. Confirm it to book the filament.",
        ),
        (
            AlertCode.PRINT_FINISHED,
            {"duration_s": None},
            "Two-tone label finished",
            "Confirm it to book the filament.",
        ),
        (
            AlertCode.RESULT_UNKNOWN,
            {"last_printing_at": _iso(31), "seen_at": _iso(52)},
            "Print ended, result unknown",
            "Two-tone label was printing at 18:31 and gone at 18:52.",
        ),
        (
            AlertCode.PRINT_CANCELLED,
            {"progress_pct": 47},
            "Two-tone label was cancelled",
            "The printer reported it cancelled, at 47 %.",
        ),
    ],
)
def test_the_words_of_how_a_print_ended(
    code: AlertCode, evidence: dict[str, Any], title: str, text: str
) -> None:
    assert words(_facts(code, (36, None), evidence=evidence), LABEL) == (title, text)


def test_time_that_filamentry_was_off_is_no_part_of_an_outage() -> None:
    stretch = Stretch(at(16), at(36), unwatched=((at(20), at(26)),))
    facts = _facts(AlertCode.CAMERA_LOST, stretches=(stretch,), is_closed=True, closed_by="problem")

    assert words(facts, NOBODY)[0] == "No camera picture for 14 min"


@pytest.mark.parametrize(
    ("seen_in", "seconds", "text"),
    [
        (1, 0, "Seen in one picture, at 18:00."),
        (2, 30, "Seen in two pictures, at 18:00 and 30 s later."),
        (5, 120, "Seen in five pictures, from 18:00 to 18:02."),
        (12, 330, "Seen in 12 pictures, from 18:00 to 18:05."),
    ],
)
def test_how_often_a_possible_problem_was_seen(seen_in: int, seconds: int, text: str) -> None:
    last: datetime = at(0) + timedelta(seconds=seconds)
    facts = _facts(AlertCode.LOOSE_STRANDS, (0, None), seen_in=seen_in, last_seen_at=last)

    assert words(facts, NOBODY) == ("Possible loose strands", text)

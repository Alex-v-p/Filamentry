"""How much of a print was checked: every row of D7 "What a percentage leaves out"."""

from collections.abc import Iterable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Literal

import pytest

from filamentry.ai import coverage_rules
from filamentry.ai.contracts import MissReason
from filamentry.ai.coverage_rules import (
    LOOK_EVERY,
    CheckingChange,
    Look,
    Period,
    PrintCoverage,
    PrintRecord,
    look_due_at,
    percentage,
)

STRANDS = "loose_strands"
CORNER = "lifted_corner"


def at(clock: str) -> datetime:
    """A moment on the day of the recording: "18:31" or "18:31:30"."""
    return datetime.fromisoformat(f"2026-01-15T{clock}").replace(tzinfo=UTC)


def looks(first: str, last: str, reason: MissReason | None = None) -> list[Look]:
    """One look every 30 seconds, both ends included; missed when there is a reason."""
    state: Literal["checked", "missed"] = "missed" if reason else "checked"
    count = (at(last) - at(first)) // LOOK_EVERY + 1

    return [Look(at(first) + n * LOOK_EVERY, state, reason) for n in range(count)]


def record(
    start: str | None, now: str, seen: Iterable[Look] = (), *, last_status: str | None = None
) -> PrintRecord:
    """A print that still runs, with a status of this moment unless told otherwise."""
    return PrintRecord(
        now=at(now),
        started_at=at(start) if start else None,
        first_status_at=at(start) if start else None,
        last_status_at=at(last_status or now),
        has_ended=False,
        ended_at=None,
        expected_end_at=None,
        looks=tuple(seen),
    )


def bar(result: PrintCoverage) -> list[tuple[str, str, str, int]]:
    """The stretches as (kind, from, to, looks)."""
    return [
        (piece.kind, f"{piece.began_at:%H:%M:%S}", f"{piece.ended_at:%H:%M:%S}", piece.looks)
        for piece in result.stretches
    ]


def assert_no_holes(result: PrintCoverage) -> None:
    for piece, following in zip(result.stretches, result.stretches[1:], strict=False):
        assert piece.ended_at == following.began_at

    assert sum(piece.looks for piece in result.stretches) == result.expected


# The recording: camera lost 18:16 to 18:26 and after 18:31:30, status lost after 18:31:30.
RECORDING = [
    *looks("18:01:30", "18:16:00"),
    *looks("18:16:30", "18:25:30", MissReason.NO_FRAME),
    *looks("18:26:00", "18:31:30"),
    *looks("18:32:00", "18:35:30", MissReason.NO_FRAME),
]


def recording(now: str, last_status: str) -> PrintRecord:
    seen = [look for look in RECORDING if look.due_at <= at(now)]

    return replace(record("18:01", now, seen, last_status=last_status), is_demo=True)


@pytest.mark.parametrize(
    ("now", "last_status", "expected", "checked", "percent", "claim"),
    [
        ("18:01:00", "18:01:00", 0, 0, None, "of_print"),
        ("18:11:00", "18:11:00", 20, 20, 100, "of_print"),
        ("18:16:00", "18:16:00", 30, 30, 100, "of_print"),
        ("18:21:00", "18:21:00", 40, 30, 75, "of_print"),
        ("18:26:00", "18:21:00", 50, 31, 62, "so_far"),
        ("18:31:00", "18:31:00", 60, 41, 68, "of_print"),
        ("18:31:30", "18:31:30", 61, 42, 69, "of_print"),
        ("18:33:00", "18:31:30", 64, 42, 66, "so_far"),
    ],
)
def test_every_step_of_the_recording(
    now: str, last_status: str, expected: int, checked: int, percent: int | None, claim: str
) -> None:
    result = coverage_rules.coverage(recording(now, last_status))

    assert (result.expected, result.checked, result.percent) == (expected, checked, percent)
    assert result.claim == claim
    assert result.is_demo
    assert_no_holes(result)


@pytest.mark.parametrize("now", ["18:36", "19:00", "19:30"])
def test_recording_counts_until_the_last_status_when_nobody_saw_the_end(now: str) -> None:
    ended = replace(recording(now, "18:31:30"), has_ended=True)
    result = coverage_rules.coverage(ended)

    assert (result.checked, result.expected, result.percent) == (42, 61, 69)
    assert result.claim == "until_last_status"
    assert not result.end_known
    assert result.counted_until == at("18:31:30")
    assert result.last_checked_at == at("18:31:30")
    assert bar(result) == [
        ("checked", "18:01:00", "18:16:00", 30),
        ("not_checked", "18:16:00", "18:26:00", 19),
        ("checked", "18:26:00", "18:31:30", 12),
    ]
    assert result.missed == ((MissReason.NO_FRAME, 19),)


def test_an_end_that_is_given_later_counts_up_to_that_end() -> None:
    ended = replace(recording("19:00", "18:31:30"), has_ended=True, ended_at=at("18:34"))
    result = coverage_rules.coverage(ended)

    assert (result.checked, result.expected) == (42, 66)
    assert result.claim == "of_print" and result.end_known


@pytest.mark.parametrize(
    ("checked", "expected", "percent"),
    [
        (0, 0, None),
        (0, 61, None),
        (42, 61, 69),
        (199, 200, 99),
        (1, 1000, 1),
        (200, 200, 100),
        (1, 8, 13),
    ],
)
def test_percentage_never_flatters_and_never_says_zero(
    checked: int, expected: int, percent: int | None
) -> None:
    assert percentage(checked, expected) == percent


@pytest.mark.parametrize(
    "reason",
    [
        MissReason.NO_FRAME,
        MissReason.STALE_FRAME,
        MissReason.FROZEN_FRAME,
        MissReason.MODEL_UNAVAILABLE,
        MissReason.MODEL_TIMEOUT,
        MissReason.INVALID_REPLY,
        MissReason.SKIPPED,
        MissReason.NOT_RUN,
    ],
)
def test_a_missed_look_counts_as_not_checked_with_its_reason(reason: MissReason) -> None:
    seen = [*looks("18:01:30", "18:05:00"), *looks("18:05:30", "18:06:00", reason)]
    result = coverage_rules.coverage(record("18:01", "18:06", seen))

    assert (result.checked, result.expected) == (8, 10)
    assert result.missed == ((reason, 2),)
    assert result.stretches[-1].reason is reason
    assert result.stretches[-1].began_at == at("18:05:00")


def test_reasons_come_most_frequent_first() -> None:
    seen = [
        *looks("18:01:30", "18:02:00", MissReason.NO_FRAME),
        *looks("18:02:30", "18:04:00", MissReason.INVALID_REPLY),
    ]

    result = coverage_rules.coverage(record("18:01", "18:04", seen))

    assert result.missed == ((MissReason.INVALID_REPLY, 4), (MissReason.NO_FRAME, 2))


def test_a_look_that_still_waits_is_not_counted_and_ends_the_bar() -> None:
    seen = [*looks("18:01:30", "18:05:00"), Look(at("18:05:30"), "waiting")]
    waiting = record("18:01", "18:06:20", seen)
    result = coverage_rules.coverage(waiting)

    assert (result.checked, result.expected) == (8, 8)
    assert result.stretches[-1].ended_at == at("18:05:00")

    # After 60 seconds it was too late.
    late = coverage_rules.coverage(
        replace(waiting, now=at("18:06:31"), last_status_at=at("18:06:31"))
    )

    assert late.missed[0] == (MissReason.MODEL_TIMEOUT, 1)


def test_a_pause_right_after_a_waiting_look_does_not_make_that_look_seem_checked() -> None:
    seen = [*looks("18:01:30", "18:05:00"), Look(at("18:05:30"), "waiting")]
    paused = replace(record("18:01", "18:06:00", seen), pauses=(Period(at("18:05:40"), None),))

    assert bar(coverage_rules.coverage(paused)) == [("checked", "18:01:00", "18:05:00", 8)]


def test_a_look_nobody_noted_waits_first_and_then_counts_as_not_run() -> None:
    seen = looks("18:01:30", "18:05:00")

    fresh = coverage_rules.coverage(record("18:01", "18:06:00", seen))
    late = coverage_rules.coverage(record("18:01", "18:10:00", seen))

    assert (fresh.checked, fresh.expected) == (8, 8)
    # The looks of the last 60 seconds may still come.
    assert late.missed == ((MissReason.NOT_RUN, 7),)
    assert late.checked == 8


PAUSED_PRINT = [
    *looks("18:01:30", "18:23:00"),
    *looks("18:23:30", "18:24:00", MissReason.MODEL_TIMEOUT),
    *looks("20:24:30", "20:44:00"),
]


def test_a_pause_leaves_the_count_and_stays_in_the_bar() -> None:
    ended = replace(
        record("18:01", "21:00", PAUSED_PRINT, last_status="20:44"),
        has_ended=True,
        ended_at=at("20:44"),
        pauses=(Period(at("18:24"), at("20:24")),),
    )
    result = coverage_rules.coverage(ended)

    assert (result.checked, result.expected, result.percent) == (84, 86, 98)
    assert result.claim == "while_it_printed"
    assert (result.pauses, result.paused_s) == (1, 7200)
    assert bar(result) == [
        ("checked", "18:01:00", "18:23:00", 44),
        ("not_checked", "18:23:00", "18:24:00", 2),
        ("paused", "18:24:00", "20:24:00", 0),
        ("checked", "20:24:00", "20:44:00", 40),
    ]


def test_everything_checked_around_a_pause_still_shows_the_pause() -> None:
    seen = [*looks("18:01:30", "18:24:00"), *looks("20:24:30", "20:44:00")]
    pauses = (Period(at("18:24"), at("20:24")),)
    result = coverage_rules.coverage(replace(record("18:01", "20:44", seen), pauses=pauses))

    assert (result.checked, result.expected, result.percent) == (86, 86, 100)
    assert result.claim == "while_it_printed"
    assert "paused" in {piece.kind for piece in result.stretches}


def test_paused_now_is_an_empty_piece_up_to_now() -> None:
    seen = looks("18:01:30", "18:24:00")
    paused = replace(record("18:01", "18:30:10", seen), pauses=(Period(at("18:24"), None),))
    result = coverage_rules.coverage(paused)

    assert (result.checked, result.expected) == (46, 46)
    assert bar(result)[-1] == ("paused", "18:24:00", "18:30:10", 0)


def test_a_pause_shorter_than_a_look_is_shown_without_changing_the_count() -> None:
    seen = looks("18:01:30", "18:06:00")
    pauses = (Period(at("18:03:05"), at("18:03:20")), Period(at("18:03:22"), at("18:03:28")))
    result = coverage_rules.coverage(replace(record("18:01", "18:06", seen), pauses=pauses))

    assert (result.checked, result.expected) == (10, 10)
    assert (result.pauses, result.paused_s) == (2, 21)
    assert [piece.kind for piece in result.stretches] == [
        "checked",
        "paused",
        "not_checked",
        "paused",
        "checked",
    ]
    assert_no_holes(result)


def test_a_pause_ends_where_contact_was_lost() -> None:
    """After that it may be printing, so the time counts, and not as checked."""
    seen = [
        *looks("18:01:30", "18:10:00"),
        *looks("18:20:30", "18:25:00", MissReason.NO_FRAME),
    ]
    lost = replace(
        record("18:01", "18:25", seen, last_status="18:20"),
        pauses=(Period(at("18:10"), None),),
    )
    result = coverage_rules.coverage(lost)

    assert (result.checked, result.expected) == (18, 28)
    assert result.claim == "so_far"
    assert result.paused_s == 600


@pytest.mark.parametrize(
    ("last_status", "claim"), [("18:05:30", "of_print"), ("18:05:29", "so_far")]
)
def test_a_percentage_speaks_of_the_print_only_with_a_fresh_status(
    last_status: str, claim: str
) -> None:
    seen = looks("18:01:30", "18:06:00")
    result = coverage_rules.coverage(record("18:01", "18:06", seen, last_status=last_status))

    assert result.claim == claim
    assert result.checked == 10


def test_checking_that_stopped_counts_until_the_last_status() -> None:
    seen = [
        *looks("18:00:30", "18:59:00"),
        *looks("18:59:30", "19:00:00", MissReason.MODEL_TIMEOUT),
        *looks("19:00:30", "21:10:00"),
    ]
    silent = replace(
        record("18:00", "21:40", seen, last_status="19:00"), expected_end_at=at("20:10")
    )
    result = coverage_rules.coverage(silent)

    assert (result.checked, result.expected, result.percent) == (118, 120, 98)
    assert result.claim == "until_last_status"
    assert not result.end_known
    assert result.stretches[-1].ended_at == at("19:00")
    assert result.last_checked_at == at("18:59")

    # One hour after the expected end is not over the limit yet.
    going_on = coverage_rules.coverage(replace(silent, now=at("21:10")))

    assert going_on.claim == "so_far"


def test_checking_stops_an_hour_after_the_expected_end_also_with_a_later_status() -> None:
    late = replace(
        record("18:00", "19:30", looks("18:00:30", "19:00:00"), last_status="19:00"),
        expected_end_at=at("18:30"),
    )
    no_estimate = replace(late, expected_end_at=None)

    def claim(print_record: PrintRecord, now: str) -> str:
        return coverage_rules.coverage(replace(print_record, now=at(now))).claim

    assert claim(late, "19:30") == "so_far"
    assert claim(late, "19:30:01") == "until_last_status"
    assert claim(no_estimate, "20:00") == "so_far"
    assert claim(no_estimate, "20:00:01") == "until_last_status"


@pytest.mark.parametrize("has_ended", [False, True])
def test_a_picture_after_the_last_status_that_reached_the_limit_is_not_forgotten(
    has_ended: bool,
) -> None:
    seen = [
        *looks("18:00:30", "19:00:00"),
        Look(at("19:05"), "checked", reached=frozenset({STRANDS})),
    ]
    silent = replace(
        record("18:00", "20:01", seen, last_status="19:00"),
        expected_end_at=at("18:30"),
        has_ended=has_ended,
    )
    result = coverage_rules.coverage(silent)

    assert (result.checked, result.expected, result.percent) == (120, 120, 100)
    assert result.last_checked_at == at("19:00")
    assert not result.nothing_seen
    assert result.reached_without_alert == 1

    alerted = coverage_rules.coverage(replace(silent, alerted_kinds=frozenset({STRANDS})))

    assert not alerted.nothing_seen
    assert alerted.reached_without_alert == 0


def test_time_before_detection_was_turned_on_is_not_checked() -> None:
    turned_on = replace(
        record("18:01", "18:16", looks("18:11:30", "18:16:00")),
        stopped_by_at_start=MissReason.DETECTION_OFF,
        changes=(CheckingChange(at("18:11"), None),),
    )
    result = coverage_rules.coverage(turned_on)

    assert (result.checked, result.expected, result.percent) == (10, 30, 33)
    assert result.missed == ((MissReason.NOT_ON_YET, 20),)
    assert bar(result) == [
        ("not_checked", "18:01:00", "18:11:00", 20),
        ("checked", "18:11:00", "18:16:00", 10),
    ]


@pytest.mark.parametrize(
    "reason", [MissReason.DETECTION_OFF, MissReason.AI_OFF, MissReason.NO_PICTURE_MODEL]
)
def test_the_percentage_goes_down_after_checking_was_turned_off(reason: MissReason) -> None:
    seen = [look for look in RECORDING if look.due_at <= at("18:31:30")]
    off = replace(record("18:01", "18:32", seen), changes=(CheckingChange(at("18:32"), reason),))
    result = coverage_rules.coverage(off)

    assert (result.checked, result.expected, result.percent) == (42, 62, 68)
    assert result.stretches[-1].reason is reason
    assert result.stretches[-1].began_at == at("18:32")

    later = coverage_rules.coverage(replace(off, now=at("18:37"), last_status_at=at("18:37")))

    assert (later.checked, later.expected, later.percent) == (42, 72, 58)
    assert (reason, 11) in later.missed


def test_detection_that_was_never_on_gives_no_percentage_and_no_bar() -> None:
    off = replace(record("18:01", "18:31"), stopped_by_at_start=MissReason.DETECTION_OFF)
    result = coverage_rules.coverage(off)

    assert (result.percent, result.expected, result.stretches) == (None, 0, ())
    assert not result.nothing_seen


def test_ai_that_goes_off_while_detection_is_off_changes_nothing() -> None:
    """The switch goes first, so the reason stays the same and detection was never on."""
    off = replace(
        record("18:01", "18:31"),
        stopped_by_at_start=MissReason.DETECTION_OFF,
        changes=(CheckingChange(at("18:11"), MissReason.DETECTION_OFF),),
    )
    never_on = coverage_rules.coverage(off)

    assert (never_on.percent, never_on.expected, never_on.stretches) == (None, 0, ())

    # Any other reason says that detection was turned on, here while AI was off.
    turned_on = coverage_rules.coverage(
        replace(off, changes=(CheckingChange(at("18:11"), MissReason.AI_OFF),))
    )

    assert dict(turned_on.missed) == {MissReason.NOT_ON_YET: 20, MissReason.AI_OFF: 40}


def test_not_one_checked_picture_is_a_hatched_bar_without_a_percentage() -> None:
    seen = looks("18:01:30", "18:31:30", MissReason.NO_FRAME)
    result = coverage_rules.coverage(record("18:01", "18:31:30", seen))

    assert (result.percent, result.expected) == (None, 61)
    assert bar(result) == [("not_checked", "18:01:00", "18:31:30", 61)]
    assert not result.nothing_seen


def test_the_sample_ai_does_not_check_a_print_of_an_own_printer() -> None:
    own = replace(record("18:01", "18:06"), stopped_by_at_start=MissReason.SAMPLE_AI_ONLY)
    result = coverage_rules.coverage(own)

    assert result.missed == ((MissReason.SAMPLE_AI_ONLY, 10),)
    assert result.percent is None


def test_unwatched_time_is_not_checked_also_when_the_printer_was_paused_meanwhile() -> None:
    seen = [*looks("18:01:30", "18:10:00"), *looks("18:40:30", "18:45:00")]
    unwatched = replace(
        record("18:01", "18:45", seen),
        pauses=(Period(at("18:10"), at("18:40")),),
        not_watched=(Period(at("18:20"), at("18:30")),),
    )
    result = coverage_rules.coverage(unwatched)

    assert result.missed == ((MissReason.WATCHING_PAUSED, 20),)
    assert (result.checked, result.expected) == (28, 48)
    assert (result.pauses, result.paused_s) == (1, 1200)
    assert [piece.kind for piece in result.stretches] == [
        "checked",
        "paused",
        "not_checked",
        "paused",
        "checked",
    ]


def test_a_start_worked_out_from_the_elapsed_time_counts_from_there() -> None:
    joined = replace(
        record("18:01", "18:16", looks("18:11:30", "18:16:00")), first_status_at=at("18:11")
    )
    result = coverage_rules.coverage(joined)

    assert (result.checked, result.expected) == (10, 30)
    assert result.missed == ((MissReason.BEFORE_FIRST_STATUS, 20),)
    assert result.start_known


def test_an_unknown_start_counts_from_the_first_status_and_says_so() -> None:
    joined = replace(
        record(None, "18:15", looks("18:10:30", "18:15:00")), first_status_at=at("18:10")
    )
    result = coverage_rules.coverage(joined)

    assert (result.percent, result.claim) == (100, "since_first_status")
    assert not result.start_known
    assert result.stretches[0].began_at == at("18:10")


def test_a_print_nobody_saw_has_no_numbers() -> None:
    unseen = replace(record(None, "18:15"), last_status_at=None, has_ended=True)
    result = coverage_rules.coverage(unseen)

    assert (result.percent, result.counted_until, result.stretches) == (None, None, ())


def test_an_isolated_checked_picture_never_makes_the_time_around_it_look_checked() -> None:
    seen = [
        *looks("18:01:30", "18:03:00", MissReason.NO_FRAME),
        *looks("18:03:30", "18:03:30"),
        *looks("18:04:00", "18:06:00", MissReason.NO_FRAME),
    ]
    result = coverage_rules.coverage(record("18:01", "18:06", seen))

    assert result.checked == 1
    assert bar(result)[1] == ("checked", "18:03:30", "18:03:30", 1)


def test_nothing_seen_needs_a_checked_picture_and_none_above_the_limit() -> None:
    clear = record("18:01", "18:06", looks("18:01:30", "18:06:00"))
    single = replace(
        clear, looks=(*clear.looks[:-1], replace(clear.looks[-1], reached=frozenset({STRANDS})))
    )
    alerted = replace(single, alerted_kinds=frozenset({STRANDS}))
    other_kind = replace(single, alerted_kinds=frozenset({CORNER}))

    assert coverage_rules.coverage(clear).nothing_seen

    seen_once = coverage_rules.coverage(single)

    assert not seen_once.nothing_seen
    assert seen_once.reached_without_alert == 1

    with_alert = coverage_rules.coverage(alerted)

    assert not with_alert.nothing_seen
    assert with_alert.reached_without_alert == 0
    assert coverage_rules.coverage(other_kind).reached_without_alert == 1


def test_the_last_check_has_the_time_of_its_picture() -> None:
    seen = [Look(at("18:01:30"), "checked", picture_at=at("18:01:26"))]
    result = coverage_rules.coverage(record("18:01", "18:01:30", seen))

    assert result.last_checked_at == at("18:01:26")


def test_the_same_look_twice_counts_once() -> None:
    seen = looks("18:01:30", "18:06:00")
    twice = [*seen, *looks("18:01:30", "18:06:00", MissReason.MODEL_TIMEOUT)]

    assert coverage_rules.coverage(record("18:01", "18:06", twice)).percent == 100


def test_looks_are_due_every_30_seconds_from_the_start() -> None:
    start = at("18:01:07")

    assert look_due_at(start, start + timedelta(seconds=29)) is None
    assert look_due_at(start, start + timedelta(seconds=30)) == at("18:01:37")
    assert look_due_at(start, start + timedelta(seconds=95)) == at("18:02:37")

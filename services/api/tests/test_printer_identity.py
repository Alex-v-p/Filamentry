"""The same print or another one, and how its start is known (D6, "Is it the same print?",
"Start"; criterion 23)."""

from datetime import timedelta

import pytest
from sqlalchemy import select

from filamentry.printer.contracts import (
    AttemptState,
    ObservedChannel,
    PrinterObservation,
    PrinterStatus,
    StartKnown,
)
from filamentry.printer.models import AttemptSlot
from tests.test_printer_support import (
    START,
    Bench,
    Others,
    attempts_of,
    bench,
    look,
    others,
    printer_settings,
    reading,
)

pytestmark = pytest.mark.postgres
__all__ = ["bench", "others", "printer_settings"]

MINUTE = 60


def _nameless(seconds: int, elapsed: int | None, progress: float | None) -> PrinterObservation:
    """A printer without an identity of its own. Its prints take an hour."""
    remaining = None if elapsed is None else 3600 - elapsed

    return look(seconds, job=None, label="Test clip", progress=progress, remaining=remaining)


# --- With an identity -----------------------------------------------------------------------------


def test_the_same_identity_is_the_same_print_also_when_the_percentage_falls(
    bench: Bench, others: Others
) -> None:
    bench.see(look(0, progress=60))
    bench.see(look(600, progress=0))

    assert len(attempts_of(bench.factory)) == 1


def test_another_identity_is_another_print_without_a_question(bench: Bench, others: Others) -> None:
    bench.see(look(0, job="a", progress=60))
    bench.see(look(10, job="b", progress=61))

    first, second = attempts_of(bench.factory)
    assert first.state == AttemptState.ENDED_UNKNOWN
    assert not second.possible_duplicate


# --- Without one ----------------------------------------------------------------------------------


def test_the_same_name_after_a_gap_with_more_elapsed_time_is_one_print(
    bench: Bench, others: Others
) -> None:
    bench.see(_nameless(0, 20 * MINUTE, 33))
    bench.see(_nameless(10 * MINUTE, 30 * MINUTE, 50))

    assert len(attempts_of(bench.factory)) == 1


@pytest.mark.parametrize(
    ("elapsed", "progress"),
    [
        # Its time went back.
        (4 * MINUTE, 4),
        # More elapsed, but it would have started after the first was last seen printing.
        (25 * MINUTE, 41),
    ],
)
def test_the_same_name_after_a_gap_can_be_a_second_print(
    bench: Bench, others: Others, elapsed: int, progress: float
) -> None:
    bench.see(_nameless(0, 20 * MINUTE, 33))
    bench.see(_nameless(40 * MINUTE, elapsed, progress))

    first, second = attempts_of(bench.factory)
    assert first.state == AttemptState.ENDED_UNKNOWN
    assert first.ended_by == START + timedelta(minutes=40)
    assert second.possible_duplicate


def test_a_look_without_a_time_left_does_not_hide_a_second_print(
    bench: Bench, others: Others
) -> None:
    """Else only the percentage would count, and that is higher."""
    bench.see(_nameless(0, 20 * MINUTE, 30))
    bench.see(_nameless(10, None, 30))
    bench.see(_nameless(6 * 60 * MINUTE, 25 * MINUTE, 40))

    first, second = attempts_of(bench.factory)
    assert first.state == AttemptState.ENDED_UNKNOWN
    assert second.possible_duplicate


def test_a_print_that_starts_over_without_idle_in_between_is_possibly_the_same(
    bench: Bench, others: Others
) -> None:
    bench.see(_nameless(0, 3590, 100))
    bench.see(_nameless(10, 140, 4))

    assert [one.possible_duplicate for one in attempts_of(bench.factory)] == [False, True]


def test_a_finish_that_moves_later_does_not_cut_a_print_in_two(
    bench: Bench, others: Others
) -> None:
    bench.see(_nameless(0, 20 * MINUTE, 33))
    bench.see(_nameless(10, 12 * MINUTE, 34))

    assert len(attempts_of(bench.factory)) == 1


def test_a_long_pause_during_a_gap_is_no_second_print(bench: Bench, others: Others) -> None:
    bench.see(_nameless(0, 5 * MINUTE, 8))
    paused = _nameless(40 * MINUTE, 6 * MINUTE, 10)
    bench.see(paused.model_copy(update={"status": reading("paused", paused.observed_at)}))

    assert len(attempts_of(bench.factory)) == 1


@pytest.mark.parametrize(
    ("seconds", "progress", "prints"),
    [
        (10, 20, 1),  # no gap: always the same print
        (10 * MINUTE, 60, 1),
        (10 * MINUTE, None, 1),
        (10 * MINUTE, 20, 2),
    ],
)
def test_without_elapsed_time_only_a_fall_after_a_gap_makes_another_print(
    bench: Bench, others: Others, seconds: int, progress: float | None, prints: int
) -> None:
    bench.see(_nameless(0, None, 50))
    bench.see(_nameless(seconds, None, progress))

    assert len(attempts_of(bench.factory)) == prints


@pytest.mark.parametrize(
    ("status", "label", "is_asked"),
    [
        (PrinterStatus.FINISHED, "Test clip", True),
        (PrinterStatus.FINISHED, None, True),
        (PrinterStatus.IDLE, "Test clip", False),
        (PrinterStatus.FINISHED, "Bracket", False),
    ],
)
def test_the_question_comes_only_for_the_same_name_without_idle_in_between(
    bench: Bench, others: Others, status: PrinterStatus, label: str | None, is_asked: bool
) -> None:
    bench.see(_nameless(0, 3000, 80))
    bench.see(look(10, status, job=None, label="Test clip", progress=100))
    # What the printer says after it was idle doesn't take that back.
    bench.see(look(20, PrinterStatus.FINISHED, job=None, label="Test clip", progress=100))
    bench.see(look(30, job=None, label=label, progress=0))

    assert [one.possible_duplicate for one in attempts_of(bench.factory)] == [False, is_asked]


# --- The start ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("idle_before_s", "progress", "start_is"),
    [
        (30, 12, StartKnown.SEEN),
        (31, 0, StartKnown.RANGE),
        (300, 0, StartKnown.RANGE),
        (301, 0, StartKnown.FIRST_REPORT),
        (301, 1, StartKnown.ALREADY_PRINTING),
        (None, 0, StartKnown.FIRST_REPORT),
        (None, 34, StartKnown.ALREADY_PRINTING),
    ],
)
def test_how_the_start_is_known(
    bench: Bench,
    others: Others,
    idle_before_s: int | None,
    progress: float,
    start_is: StartKnown,
) -> None:
    if idle_before_s is not None:
        bench.see(look(0, PrinterStatus.IDLE, progress=None))

    began = idle_before_s or 0
    bench.see(look(began, progress=progress))
    bench.see(look(began + 10, PrinterStatus.FINISHED, progress=100))

    [attempt] = attempts_of(bench.factory)
    is_exact = start_is in (StartKnown.SEEN, StartKnown.FIRST_REPORT)
    assert (attempt.start_is, attempt.started_at) == (start_is, look(began).observed_at)
    assert attempt.started_after == (START if start_is is StartKnown.RANGE else None)
    # Only with both ends seen it has a length; otherwise that is "at least".
    assert attempt.elapsed_s == (10 if is_exact else None)


# --- Slots ----------------------------------------------------------------------------------------


def test_every_look_at_a_running_print_notes_the_slot_in_use(bench: Bench, others: Others) -> None:
    def seen(seconds: int, active: int, status: PrinterStatus) -> PrinterObservation:
        channels = tuple(
            ObservedChannel(channel=number, condition="loaded", active=number == active)
            for number in (1, 2, 3)
        )
        one = look(seconds, status)

        return one.model_copy(update={"channels": reading(channels, one.observed_at)})

    # While it prepares, the slot of the last print can still be active.
    bench.see(seen(0, 3, PrinterStatus.PREPARING))
    bench.see(seen(10, 1, PrinterStatus.PRINTING))
    bench.see(seen(20, 2, PrinterStatus.PRINTING))
    bench.see(seen(30, 1, PrinterStatus.PRINTING))

    with bench.factory() as session:
        noted = session.scalars(select(AttemptSlot).order_by(AttemptSlot.channel)).all()

    assert [(one.channel, one.last_seen_at) for one in noted] == [
        (1, look(30).observed_at),
        (2, look(20).observed_at),
    ]

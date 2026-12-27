"""The two ordered tables of the planner page: the status of a row, and the headline (D5)."""

from datetime import timedelta

import pytest

from filamentry.demo.data import at
from filamentry.imports.contracts import EstimateState
from filamentry.planner.follow.headline import HeadlineFacts, headline_code
from filamentry.planner.follow.row_status import (
    FiguresOfRow,
    PrintOfRow,
    RowFacts,
    row_status,
)
from filamentry.planner.follow.times import local_day
from filamentry.planner.plan_contracts import LeftOut, LeftOutBy, PlanLeftOutReason, RowStatus
from filamentry.planner.schemas_follow import HeadlineCode
from filamentry.printer.contracts import AttemptState

CURRENT = FiguresOfRow(EstimateState.CURRENT)


def printed(
    outcome: AttemptState = AttemptState.SUCCEEDED,
    *,
    is_confirmed: bool = True,
    good: int | None = None,
    pieces: int | None = None,
) -> RowFacts:
    return RowFacts(print=PrintOfRow(True, is_confirmed, outcome, good, pieces), figures=CURRENT)


def left_out(reason: PlanLeftOutReason) -> RowFacts:
    return RowFacts(left_out=LeftOut(LeftOutBy.PLANNER, reason), figures=CURRENT)


ROWS = [
    (printed(AttemptState.FAILED), RowStatus.FAILED),
    (printed(AttemptState.SUCCEEDED, good=1, pieces=2), RowStatus.PARTLY_GOOD),
    # No good pieces at all is a failure, whatever the printer said.
    (printed(AttemptState.SUCCEEDED, good=0, pieces=2), RowStatus.FAILED),
    (printed(AttemptState.CANCELLED), RowStatus.CANCELLED),
    # A result that only the printer gave waits for the owner.
    (printed(AttemptState.FAILED, is_confirmed=False), RowStatus.TO_CONFIRM),
    (RowFacts(print=PrintOfRow(False, False, AttemptState.RUNNING)), RowStatus.PRINTING),
    (printed(good=2, pieces=2), RowStatus.FINISHED),
    # Nobody counted the pieces: that is never 0.
    (printed(), RowStatus.FINISHED),
    (RowFacts(left_out=LeftOut(LeftOutBy.OWNER)), RowStatus.LEFT_OUT_BY_YOU),
    # "No estimate" comes before "No red spool".
    (
        RowFacts(left_out=LeftOut(LeftOutBy.PLANNER, PlanLeftOutReason.NO_SPOOL)),
        RowStatus.NO_ESTIMATE,
    ),
    (RowFacts(waits_for_slice=True), RowStatus.WAITS_FOR_SLICE),
    (
        RowFacts(figures=FiguresOfRow(EstimateState.OLD, holds_older_version=True)),
        RowStatus.NEEDS_NEW_SLICE,
    ),
    (RowFacts(figures=FiguresOfRow(EstimateState.OLD)), RowStatus.OLD_ESTIMATE),
    (RowFacts(figures=FiguresOfRow(EstimateState.COULDNT_COMPARE)), RowStatus.OLD_ESTIMATE),
    (RowFacts(figures=FiguresOfRow(EstimateState.NOT_CONFIRMED)), RowStatus.NOT_CONFIRMED),
    (left_out(PlanLeftOutReason.SPOOL_NOT_WEIGHED), RowStatus.SPOOL_NOT_WEIGHED),
    (left_out(PlanLeftOutReason.SPOOL_IN_USE), RowStatus.SPOOL_IN_USE),
    (left_out(PlanLeftOutReason.NO_SPOOL), RowStatus.NO_SPOOL),
    (left_out(PlanLeftOutReason.DEADLINE), RowStatus.DEADLINE),
    (left_out(PlanLeftOutReason.TOO_LITTLE_FILAMENT), RowStatus.TOO_LITTLE_FILAMENT),
    (left_out(PlanLeftOutReason.WAITS_FOR_PLATE), RowStatus.WAITS_FOR_PLATE),
    # A planned plate on a spool that fell short, which goes before its fit check.
    (
        RowFacts(figures=CURRENT, is_short=True, waits_for_fit=True),
        RowStatus.TOO_LITTLE_FILAMENT,
    ),
    (RowFacts(figures=FiguresOfRow(EstimateState.OLD), is_short=True), RowStatus.OLD_ESTIMATE),
    (RowFacts(figures=CURRENT, waits_for_fit=True), RowStatus.WAITS_FOR_FIT),
    (RowFacts(figures=CURRENT), RowStatus.PLANNED),
]


@pytest.mark.parametrize(("facts", "status"), ROWS)
def test_a_row_has_the_first_status_that_applies(facts: RowFacts, status: RowStatus) -> None:
    assert row_status(facts) is status


NOW = at("2026-01-15 18:16")


def headline(**changes: object) -> HeadlineCode:
    values: dict[str, object] = {
        "now": NOW,
        "today": local_day(NOW),
        "bed_is_empty": True,
        "bed_is_uncertain": False,
        "has_clock_times": True,
        "to_print": 3,
        "next_waits_for_slice": False,
        "needed_at": NOW,
        "needed_on": local_day(NOW),
    }

    return headline_code(HeadlineFacts(**(values | changes)))  # type: ignore[arg-type]


LATER = NOW + timedelta(minutes=45)
TOMORROW = NOW + timedelta(hours=13)

HEADLINES: list[tuple[dict[str, object], HeadlineCode]] = [
    ({}, HeadlineCode.START_NOW),
    ({"bed_is_uncertain": True}, HeadlineCode.CHECK_BED),
    ({"bed_is_empty": False, "bed_is_uncertain": True}, HeadlineCode.TAKE_IT_OFF),
    ({"needed_at": LATER}, HeadlineCode.BE_BACK_TODAY),
    ({"needed_at": TOMORROW, "needed_on": local_day(TOMORROW)}, HeadlineCode.BE_BACK_LATER),
    ({"next_waits_for_slice": True}, HeadlineCode.ADD_SLICE),
    ({"next_waits_for_slice": True, "needed_at": None}, HeadlineCode.ADD_SLICE),
    ({"has_clock_times": False}, HeadlineCode.NO_CLOCK_TIMES),
    ({"to_print": 0, "needed_at": None}, HeadlineCode.ALL_PRINTED),
    # The last one still lies on the bed.
    ({"to_print": 0, "bed_is_empty": False}, HeadlineCode.TAKE_IT_OFF),
]


@pytest.mark.parametrize(("changes", "code"), HEADLINES)
def test_the_headline_says_the_first_thing_to_do(
    changes: dict[str, object], code: HeadlineCode
) -> None:
    assert headline(**changes) is code

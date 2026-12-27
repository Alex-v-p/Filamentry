"""The one rule for the fit of a test print, without a database."""

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from filamentry.planner.fit_rule import open_test, print_fits
from filamentry.planner.plan_contracts import FitCheckAnswer
from filamentry.printer.contracts import (
    AttemptContent,
    AttemptOrigin,
    AttemptState,
    AttemptSummary,
)

CLIP, SLEEVE = uuid4(), uuid4()
FITS, WRONG, UNSURE = FitCheckAnswer.FITS, FitCheckAnswer.DOES_NOT_FIT, FitCheckAnswer.NOT_SURE


def printed(clip: int | None, sleeve: int | None) -> AttemptSummary:
    """One piece of both; here a revision has the ID of its part."""
    return AttemptSummary(
        attempt_id=uuid4(),
        planned_run_id=uuid4(),
        plate_id=uuid4(),
        contents=(
            AttemptContent(CLIP, 1, clip, None),
            AttemptContent(SLEEVE, 1, sleeve, None),
        ),
        origin=AttemptOrigin.MANUAL,
        state=AttemptState.SUCCEEDED,
        simulated=False,
        started_at=None,
        ended_after=None,
        ended_by=None,
        usage_confirmed=True,
        recorded_at=datetime(2026, 1, 15, tzinfo=UTC),
    )


@pytest.mark.parametrize(
    ("clip", "sleeve", "answers", "fits"),
    [
        (1, 1, {CLIP: FITS, SLEEVE: FITS}, True),
        (1, 1, {CLIP: FITS}, False),
        (1, 1, {CLIP: FITS, SLEEVE: UNSURE}, False),
        (1, 1, {}, False),
        # Not counted yet: it can be a good one.
        (1, None, {CLIP: FITS}, False),
        (None, None, {CLIP: FITS, SLEEVE: FITS}, True),
        # Nobody can say whether a bad piece fits, unless the owner did.
        (1, 0, {CLIP: FITS}, True),
        (1, 0, {CLIP: FITS, SLEEVE: UNSURE}, True),
        (1, 0, {CLIP: FITS, SLEEVE: WRONG}, False),
        (0, 0, {CLIP: FITS, SLEEVE: FITS}, False),
    ],
)
def test_every_part_with_a_good_piece_has_to_fit(
    clip: int | None, sleeve: int | None, answers: dict[UUID, str], fits: bool
) -> None:
    assert print_fits(printed(clip, sleeve), answers, lambda revision_id: revision_id) is fits


def test_without_a_print_or_a_known_part_nothing_fits() -> None:
    answers = {CLIP: FITS, SLEEVE: FITS}

    assert not print_fits(None, answers, lambda revision_id: revision_id)
    assert not print_fits(printed(1, 1), answers, lambda _: None)


@dataclass(frozen=True)
class Try:
    copy_number: int
    try_number: int
    fits: bool = False


def test_one_print_that_fits_is_enough_and_else_the_last_try_of_the_first_copy_counts() -> None:
    tries = [Try(2, 1), Try(1, 1), Try(1, 2)]

    assert open_test(tries, lambda one: one.fits) == Try(1, 2)
    assert open_test([*tries, Try(2, 2, fits=True)], lambda one: one.fits) is None
    assert open_test([], lambda one: False) is None

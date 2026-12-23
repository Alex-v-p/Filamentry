"""What a trial counts (acceptance A46 and D7 "What is counted"). The scores are made up."""

from collections.abc import Sequence

import pytest

from filamentry.ai.contracts import DetectionKind, Sensitivity
from filamentry.ai.detection_rules import THRESHOLDS
from filamentry.ai.trial_figures import Fine, Label, TrialFigures, TrialPicture, trial_figures

STRANDS = DetectionKind.LOOSE_STRANDS
CORNER = DetectionKind.LIFTED_CORNER
MOVED = DetectionKind.PART_MOVED
FINE = Fine.NOTHING_WRONG

MEDIUM = THRESHOLDS[Sensitivity.NORMAL]


def scores(**given: float) -> dict[DetectionKind, float]:
    return {kind: given.get(str(kind), 0.0) for kind in DetectionKind}


SEES_NOTHING = scores()
SEES_STRANDS = scores(loose_strands=0.9)
SEES_CORNER = scores(lifted_corner=0.9)

type Row = tuple[Label | None, dict[DetectionKind, float] | None]


def pictures(rows: Sequence[Row], *, every_s: int = 30) -> list[TrialPicture]:
    return [
        TrialPicture(at_s=position * every_s, label=label, scores=given)
        for position, (label, given) in enumerate(rows)
    ]


def count(
    taken: Sequence[TrialPicture], *, limit: float = MEDIUM, persistence_s: int = 30
) -> TrialFigures:
    return trial_figures(taken, limit=limit, persistence_s=persistence_s)


def test_a46_known_answers() -> None:
    rows: list[Row] = [(STRANDS, SEES_STRANDS)] * 8
    rows += [(STRANDS, SEES_NOTHING)] * 2
    rows += [(FINE, None)] * 5

    # Six hours of fine pictures at 30 s is 720, of which three pairs give a false alarm.
    for _ in range(3):
        rows += [(FINE, SEES_STRANDS)] * 2 + [(FINE, SEES_NOTHING)] * 238

    figures = count(pictures(rows))

    assert (figures.problem_pictures, figures.not_recognised) == (10, 2)
    assert figures.fine_s == 6 * 3600
    assert (figures.false_alarm_count, figures.false_alarms_per_hour) == (3, 0.5)
    assert figures.not_checked == 5
    assert (len(figures.failures), figures.failures_found, figures.usual_delay_s) == (1, 1, 30)


def test_a_failure_needs_two_pictures_in_a_row() -> None:
    rows: list[Row] = [(FINE, SEES_NOTHING), (STRANDS, SEES_STRANDS), (FINE, SEES_NOTHING)]
    figures = count(pictures([*rows, *rows, (CORNER, SEES_CORNER), (CORNER, SEES_CORNER)]))

    assert [failure.kind for failure in figures.failures] == [CORNER]
    assert figures.single_problem_pictures == 2


def test_two_problems_after_each_other_are_two_failures() -> None:
    figures = count(pictures([(STRANDS, SEES_STRANDS)] * 2 + [(CORNER, SEES_CORNER)] * 2))

    assert figures.found_by_kind() == {STRANDS: (1, 1), CORNER: (1, 1)}


@pytest.mark.parametrize(("gap_s", "failures"), [(120, 1), (121, 2)])
def test_a_gap_longer_than_the_chosen_time_plus_90_s_splits_a_failure(
    gap_s: int, failures: int
) -> None:
    moments = [0, 30, 30 + gap_s, 60 + gap_s]
    taken = [TrialPicture(moment, STRANDS, SEES_STRANDS) for moment in moments]

    assert len(count(taken).failures) == failures


def test_pictures_that_do_not_take_part_are_named_apart_and_split_nothing() -> None:
    """C28.26: 124 pictures, of which 118 go to the model."""
    taken = pictures([(STRANDS, SEES_STRANDS), (None, None), (STRANDS, SEES_STRANDS)])
    taken.insert(1, TrialPicture(5, FINE, None, left_out=True))
    taken.insert(1, TrialPicture(4, None, None, skipped=True))
    taken.insert(1, TrialPicture(3, None, None, skipped=True))
    taken += pictures([(None, None)] * 2 + [(FINE, SEES_NOTHING)] * 116)
    figures = count(taken)

    assert len(taken) == 124
    assert (figures.skipped, figures.left_out, figures.not_labelled) == (2, 1, 3)
    assert figures.sent == 118
    assert len(figures.failures) == 1
    assert figures.failures[0].pictures == (0, 5)


def test_pictures_that_were_not_checked_stay_in_their_run_but_give_no_hours() -> None:
    rows: list[Row] = [
        (STRANDS, SEES_STRANDS),
        (STRANDS, None),
        (STRANDS, SEES_STRANDS),
        (FINE, None),
        (FINE, SEES_NOTHING),
    ]
    figures = count(pictures(rows))

    assert len(figures.failures) == 1
    assert figures.failures_found == 1
    assert figures.usual_delay_s == 60
    assert (figures.fine_s, figures.not_checked) == (30, 2)


def test_a_failure_that_was_not_checked_at_all_is_not_found_and_named_apart() -> None:
    figures = count(pictures([(STRANDS, None)] * 8))

    assert (figures.failures_found, figures.failures_not_checked) == (0, 1)
    assert figures.failures[0].checked == 0
    # Nothing was measured, so there is no number of unrecognised pictures.
    assert figures.not_recognised is None
    assert figures.usual_delay_s is None


def test_nothing_to_measure_is_unknown_and_never_zero() -> None:
    only_fine = count(pictures([(FINE, SEES_NOTHING)] * 120))

    assert (only_fine.failures_found, only_fine.not_recognised) == (None, None)
    assert (only_fine.false_alarm_count, only_fine.fine_s) == (0, 3600)

    only_problems = count(pictures([(STRANDS, SEES_STRANDS)] * 2))

    assert only_problems.false_alarm_count is None
    assert only_problems.false_alarms_per_hour is None

    empty = count([])

    assert (empty.failures_found, empty.false_alarm_count) == (None, None)


def test_a_false_alarm_counts_once_per_unbroken_run() -> None:
    rows: list[Row] = [(FINE, SEES_STRANDS)] * 6
    rows += [(FINE, SEES_NOTHING)]
    rows += [(FINE, SEES_STRANDS), (FINE, None), (FINE, SEES_STRANDS)]
    rows += [(FINE, SEES_NOTHING), (FINE, SEES_STRANDS)]
    figures = count(pictures(rows))

    assert [alarm.pictures for alarm in figures.false_alarms] == [(0, 1, 2, 3, 4, 5), (7, 8, 9)]
    assert [alarm.not_checked for alarm in figures.false_alarms] == [0, 1]


def test_another_problem_than_the_label_is_a_false_alarm_and_finds_nothing() -> None:
    figures = count(pictures([(STRANDS, SEES_CORNER)] * 3))

    assert figures.failures_found == 0
    assert dict(figures.failures[0].other_kinds) == {CORNER: 3}
    assert [alarm.kind for alarm in figures.false_alarms] == [CORNER]
    assert figures.false_alarm_count == 1
    assert figures.false_alarms_per_hour is None


def test_a_false_alarm_before_a_failure_does_not_find_it() -> None:
    rows: list[Row] = [(FINE, SEES_STRANDS)] * 3
    rows += [(STRANDS, SEES_STRANDS)] + [(STRANDS, SEES_NOTHING)] * 3
    figures = count(pictures(rows))

    assert figures.false_alarm_count == 1
    assert figures.failures_found == 0


def test_an_alarm_that_goes_on_after_its_failure_is_still_one_alarm() -> None:
    figures = count(pictures([(STRANDS, SEES_STRANDS)] * 2 + [(FINE, SEES_STRANDS)] * 100))

    assert (figures.failures_found, figures.false_alarm_count) == (1, 0)


def test_an_alarm_that_goes_on_into_a_failure_fires_only_before_it() -> None:
    figures = count(pictures([(FINE, SEES_STRANDS)] * 3 + [(STRANDS, SEES_STRANDS)] * 3))

    assert (figures.failures_found, figures.false_alarm_count) == (0, 1)
    assert figures.false_alarms[0].pictures == (0, 1, 2)


def labelled(labels: str, seen: str, *, persistence_s: int) -> TrialFigures:
    """S: loose strands, F: nothing wrong. ``seen``: x where detection sees strands, ? unchecked."""
    label_of: dict[str, Label] = {"S": STRANDS, "F": FINE}
    scores_of = {"x": SEES_STRANDS, "-": SEES_NOTHING, "?": None}
    rows: list[Row] = [
        (label_of[label], scores_of[mark]) for label, mark in zip(labels, seen, strict=True)
    ]

    return count(pictures(rows), persistence_s=persistence_s)


@pytest.mark.parametrize(
    ("labels", "seen", "persistence_s", "row"),
    [
        ("SSFF", "-xx-", 30, (2,)),
        ("SSFF", "xxx-", 60, (2,)),
        ("SSFFF", "-x?xx", 60, (3, 4)),
        ("SFFFSS", "xx?xxx", 120, None),
        ("FFFSSFF", "xx?xxxx", 30, (0, 1)),
    ],
)
def test_an_alarm_that_fires_where_the_label_does_not_name_it_is_false(
    labels: str, seen: str, persistence_s: int, row: tuple[int, ...] | None
) -> None:
    """Also when the problem was seen across the border; only the pictures without it are shown."""
    figures = labelled(labels, seen, persistence_s=persistence_s)

    assert [alarm.pictures for alarm in figures.false_alarms] == ([row] if row else [])
    assert figures.failures_found == (1 if row is None else 0)


@pytest.mark.parametrize(
    ("labels", "seen", "persistence_s", "delay_s"),
    [("FSSS", "xx--", 30, 0), ("FSSS", "xxx-", 60, 30), ("FFSSS", "-xxx-", 60, 30)],
)
def test_an_alarm_that_fires_inside_a_failure_finds_it(
    labels: str, seen: str, persistence_s: int, delay_s: int
) -> None:
    figures = labelled(labels, seen, persistence_s=persistence_s)

    assert figures.failures_found == 1
    assert figures.failures[0].delay_s == delay_s
    assert figures.false_alarm_count == 0


@pytest.mark.parametrize(("score", "found"), [(0.70, 1), (0.69, 0)])
def test_the_limit_itself_counts(score: float, found: int) -> None:
    taken = pictures([(STRANDS, scores(loose_strands=score))] * 2)

    assert count(taken).failures_found == found


def test_one_high_score_never_gives_an_alarm() -> None:
    rows: list[Row] = [(FINE, SEES_NOTHING), (FINE, scores(loose_strands=0.95))]

    assert count(pictures([*rows, *rows])).false_alarm_count == 0


def test_the_same_scores_give_other_figures_per_sensitivity_and_time() -> None:
    taken = pictures([(STRANDS, scores(loose_strands=0.75))] * 3)

    assert count(taken, limit=THRESHOLDS[Sensitivity.LOW]).failures_found == 0
    assert count(taken, limit=THRESHOLDS[Sensitivity.HIGH]).failures_found == 1
    assert count(taken, persistence_s=60).usual_delay_s == 60
    assert count(taken, persistence_s=120).failures_found == 0


def test_the_alert_rule_uses_the_time_between_the_pictures() -> None:
    """Pictures 10 s apart need four in a row, but each still stands for 30 s of printing."""
    three = count(pictures([(STRANDS, SEES_STRANDS)] * 3, every_s=10))
    four = count(pictures([(STRANDS, SEES_STRANDS)] * 4, every_s=10))
    fine = count(pictures([(FINE, SEES_NOTHING)] * 4, every_s=10))

    assert (three.failures_found, four.failures_found) == (0, 1)
    assert fine.fine_s == 120


def test_the_usual_delay_is_rounded_to_30_seconds() -> None:
    quick: list[Row] = [(STRANDS, SEES_STRANDS)] * 2
    slow: list[Row] = [(STRANDS, SEES_NOTHING)] * 2 + quick
    between: list[Row] = [(FINE, SEES_NOTHING)]
    figures = count(pictures([*quick, *between, *quick, *between, *slow]))

    # 30, 30 and 90 seconds: 50 on average.
    assert figures.usual_delay_s == 60


def test_false_alarms_per_hour_over_four_and_a_half_hours() -> None:
    rows: list[Row] = []

    for _ in range(2):
        rows += [(FINE, SEES_STRANDS)] * 2 + [(FINE, SEES_NOTHING)] * 268

    figures = count(pictures(rows))

    assert figures.fine_s == 16200
    assert figures.false_alarms_per_hour == pytest.approx(0.44, abs=0.01)


def test_a_score_for_only_some_kinds_is_refused() -> None:
    with pytest.raises(ValueError, match="every kind"):
        TrialPicture(0, FINE, {STRANDS: 0.1})

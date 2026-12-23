"""The trial's arithmetic (acceptance A46), without a database."""

from filamentry.ai.detection_rules import TrialFrameResult, trial_figures

STRANDS = "loose_strands"


def _frames(labels: list[tuple[str | None, bool, bool]]) -> list[TrialFrameResult]:
    return [
        TrialFrameResult(
            offset_s=position * 30,
            expected=expected,
            checked=checked,
            found=frozenset({STRANDS}) if found else frozenset(),
        )
        for position, (expected, checked, found) in enumerate(labels)
    ]


def test_misses_false_alarms_delay_and_unchecked_frames() -> None:
    fine = (None, True, False)
    false_alarm = [(None, True, True), (None, True, True)]
    problem = [(STRANDS, True, True)] * 8 + [(STRANDS, True, False)] * 2
    unreadable = [(None, False, False)] * 5
    # Six hours of fine frames at 30 s is 720, of which 6 are flagged in three pairs.
    labels = [*problem, *unreadable]

    for _ in range(3):
        labels += [*false_alarm, *[fine] * 238]

    figures = trial_figures(_frames(labels), persistence_s=30, interval_s=30)

    assert (figures.problem_frames, figures.missed_frames) == (10, 2)
    assert figures.fine_hours == 6
    assert (figures.false_alarms, figures.false_alarms_per_hour) == (3, 0.5)
    assert (figures.episodes, figures.episodes_without_alarm) == (1, 0)
    assert figures.mean_delay_s == 30
    assert figures.frames_not_checked == 5


def test_nothing_measured_is_unknown_not_zero() -> None:
    figures = trial_figures(_frames([(None, False, False)]), persistence_s=30, interval_s=30)

    assert figures.false_alarms_per_hour is None
    assert figures.missed_frames is None and figures.mean_delay_s is None

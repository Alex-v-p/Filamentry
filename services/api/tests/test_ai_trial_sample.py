"""The sample pictures and the prepared example (D7, criterion 9). No model gave these numbers."""

import io
from collections import Counter
from zipfile import ZipFile

import pytest
from PIL import Image

from filamentry.ai import pictures, trial_sample
from filamentry.ai.contracts import DetectionKind, Sensitivity, TrialLabel
from filamentry.ai.detection_rules import THRESHOLDS
from filamentry.ai.trial_figures import Fine, TrialFigures, TrialPicture, trial_figures
from tests.test_printer_support import _handover_adapter

FOLDER = trial_sample._FOLDER


def _example(sensitivity: Sensitivity, persistence_s: int = 30) -> TrialFigures:
    prepared = trial_sample.prepared_scores()

    return trial_figures(
        [
            TrialPicture(
                at_s=30 * position,
                label=(
                    Fine.NOTHING_WRONG
                    if one.label is TrialLabel.NOTHING_WRONG
                    else DetectionKind(one.label)
                ),
                scores=(
                    {DetectionKind(kind): score for kind, score in scores.items()}
                    if (scores := prepared[one.name].scores) is not None
                    else None
                ),
            )
            for position, one in enumerate(trial_sample.sample_pictures())
        ],
        limit=THRESHOLDS[sensitivity],
        persistence_s=persistence_s,
    )


@pytest.mark.parametrize(
    ("sensitivity", "found", "false_alarms", "per_hour", "delay_s"),
    [
        (Sensitivity.LOW, 6, 0, 0.0, 120),
        (Sensitivity.NORMAL, 9, 2, 0.4, 90),
        (Sensitivity.HIGH, 11, 9, 2.0, 60),
    ],
)
def test_the_example_gives_exactly_the_numbers_of_the_design(
    sensitivity: Sensitivity, found: int, false_alarms: int, per_hour: float, delay_s: int
) -> None:
    figures = _example(sensitivity)

    assert (figures.failures_found, len(figures.failures)) == (found, 12)
    assert (figures.false_alarm_count, figures.fine_s) == (false_alarms, 4 * 3600 + 1800)
    assert round(figures.false_alarms_per_hour or 0, 1) == per_hour
    assert figures.usual_delay_s == delay_s
    assert (figures.checked, figures.not_checked, figures.problem_pictures) == (612, 28, 72)


def test_the_example_on_medium_by_kind_and_by_picture() -> None:
    figures = _example(Sensitivity.NORMAL)

    assert figures.found_by_kind() == {
        DetectionKind.LOOSE_STRANDS: (5, 5),
        DetectionKind.LIFTED_CORNER: (1, 3),
        DetectionKind.PART_MOVED: (3, 4),
    }
    assert figures.not_recognised == 19
    assert [len(alarm.pictures) for alarm in figures.false_alarms] == [2, 2]


def test_another_time_gives_the_example_other_numbers() -> None:
    medium = _example(Sensitivity.NORMAL, persistence_s=120)
    low = _example(Sensitivity.LOW, persistence_s=120)

    assert medium.false_alarm_count == 0
    assert (medium.usual_delay_s or 0) > 90
    assert (low.failures_found or 0) < 6


def test_every_sample_picture_is_the_one_that_is_listed() -> None:
    listed = trial_sample.sample_pictures()

    with ZipFile(FOLDER / "pictures.zip") as archive:
        assert archive.namelist() == [one.name for one in listed]

        for one in listed:
            data = archive.read(one.name)
            assert (pictures.file_hash(data), len(data)) == (one.sha256, one.size_bytes)
            assert pictures.pixel_hash(data) == one.pixel_sha256

    assert len(listed) == 640
    assert sum(one.size_bytes for one in listed) < 5_000_000
    assert set(trial_sample.prepared_scores()) == {one.name for one in listed}
    assert Counter(one.label for one in listed)[TrialLabel.NOTHING_WRONG] == 554


def test_every_picture_of_the_app_is_recognised() -> None:
    """Without any demo data loaded: the list comes with the app."""
    adapter = _handover_adapter()
    recorded = [adapter.frame(step) for step in range(len(adapter.ROWS))]
    shown = [data for status, data, _ in recorded if status == 200]

    assert len(shown) > 5
    assert all(trial_sample.is_known_file(pictures.file_hash(data)) for data in shown)

    for one in trial_sample.sample_pictures():
        assert trial_sample.is_known_file(one.sha256)
        assert trial_sample.is_known_picture(one.pixel_sha256)


def test_a_sample_picture_that_was_saved_again_is_still_recognised() -> None:
    data = trial_sample.data_of("sample-001.png")
    again = io.BytesIO()

    with Image.open(io.BytesIO(data)) as shown:
        shown.convert("RGB").save(again, "PNG", compress_level=1)

    pixels = pictures.pixel_hash(again.getvalue())

    assert not trial_sample.is_known_file(pictures.file_hash(again.getvalue()))
    assert pixels is not None and trial_sample.is_known_picture(pixels)

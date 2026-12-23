"""What a trial shows about detection: D7, "What is counted". No I/O.

Nothing is stored: the figures are counted from the labels and the kept scores at every read, so
another sensitivity, time or label counts at once.
"""

from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

from filamentry.ai.contracts import DetectionKind
from filamentry.ai.detection_rules import Seen, max_gap_s, streak

# Every picture stands for this long, whatever the real time between two of them.
PICTURE_S = 30
MIN_PICTURES_OF_A_FAILURE = 2
SECONDS_PER_HOUR = 3600


class Fine(StrEnum):
    """The label "Nothing wrong". A picture without any label is something else."""

    NOTHING_WRONG = "nothing_wrong"


type Label = DetectionKind | Fine


@dataclass(frozen=True)
class TrialPicture:
    """One picture of the trial, in the order of the trial."""

    at_s: float  # when it was taken, from any fixed moment
    label: Label | None  # None: not labelled
    # The score of every kind, or None: sent, but no usable answer.
    scores: Mapping[DetectionKind, float] | None
    skipped: bool = False
    left_out: bool = False

    def __post_init__(self) -> None:
        if self.scores is not None and set(self.scores) != set(DetectionKind):
            raise ValueError("A checked picture needs a score for every kind of problem.")


@dataclass(frozen=True)
class Failure:
    """An unbroken run of at least two pictures with the same problem as their label."""

    kind: DetectionKind
    pictures: tuple[int, ...]  # positions in the pictures that were given
    checked: int
    # In how many checked pictures detection saw this problem, and every other one.
    recognised: int
    other_kinds: Mapping[DetectionKind, int]
    # From its first picture to the alert. None: not found.
    delay_s: float | None

    @property
    def is_found(self) -> bool:
        return self.delay_s is not None


@dataclass(frozen=True)
class FalseAlarm:
    """The pictures of one alarm for a problem that their label doesn't name."""

    kind: DetectionKind
    pictures: tuple[int, ...]  # with those in between that weren't checked
    not_checked: int


@dataclass(frozen=True)
class TrialFigures:
    """None means there was nothing to measure it on, which is not the same as 0."""

    checked: int
    # Groups that are never added to the good ones.
    not_checked: int
    skipped: int
    left_out: int
    not_labelled: int
    single_problem_pictures: int  # a problem on one picture alone is no failure

    problem_pictures: int
    not_recognised: int | None

    failures: tuple[Failure, ...]
    failures_found: int | None
    failures_not_checked: int  # not one of their pictures was checked
    usual_delay_s: int | None  # to the nearest 30 seconds

    false_alarms: tuple[FalseAlarm, ...]
    false_alarm_count: int | None
    fine_s: int
    false_alarms_per_hour: float | None

    @property
    def sent(self) -> int:
        return self.checked + self.not_checked

    def found_by_kind(self) -> dict[DetectionKind, tuple[int, int]]:
        """Found and all failures, only of the kinds that have a failure."""
        totals = Counter(failure.kind for failure in self.failures)
        found = Counter(failure.kind for failure in self.failures if failure.is_found)

        return {kind: (found[kind], totals[kind]) for kind in DetectionKind if totals[kind]}


@dataclass(frozen=True)
class _Judged:
    """A picture that takes part, with what detection sees in it at this sensitivity."""

    position: int
    at_s: float
    label: Label
    is_checked: bool
    seen: frozenset[DetectionKind]


def trial_figures(
    pictures: Sequence[TrialPicture], *, limit: float, persistence_s: int
) -> TrialFigures:
    """``limit`` is the lowest score that counts, ``persistence_s`` how long it must last."""
    left_out = sum(picture.left_out for picture in pictures)
    skipped = sum(picture.skipped and not picture.left_out for picture in pictures)
    judged = list(_judged(pictures, limit))

    checked = [picture for picture in judged if picture.is_checked]
    problems = [picture for picture in checked if picture.label is not Fine.NOTHING_WRONG]
    fine_s = (len(checked) - len(problems)) * PICTURE_S

    runs = list(_problem_runs(judged, persistence_s))
    failures = tuple(
        _failure(kind, run, persistence_s)
        for kind, run in runs
        if len(run) >= MIN_PICTURES_OF_A_FAILURE
    )
    delays = [failure.delay_s for failure in failures if failure.delay_s is not None]
    false_alarms = tuple(
        sorted(
            (
                alarm
                for kind in DetectionKind
                for alarm in _false_alarms(judged, kind, persistence_s)
            ),
            key=lambda alarm: alarm.pictures,
        )
    )

    return TrialFigures(
        checked=len(checked),
        not_checked=len(judged) - len(checked),
        skipped=skipped,
        left_out=left_out,
        not_labelled=len(pictures) - len(judged) - skipped - left_out,
        single_problem_pictures=sum(len(run) < MIN_PICTURES_OF_A_FAILURE for _, run in runs),
        problem_pictures=len(problems),
        not_recognised=(
            sum(picture.label not in picture.seen for picture in problems) if problems else None
        ),
        failures=failures,
        failures_found=len(delays) if failures else None,
        failures_not_checked=sum(failure.checked == 0 for failure in failures),
        usual_delay_s=_nearest_picture(sum(delays) / len(delays)) if delays else None,
        false_alarms=false_alarms,
        # Without fine pictures "no false alarms" would say more than was measured.
        false_alarm_count=len(false_alarms) if fine_s or false_alarms else None,
        fine_s=fine_s,
        false_alarms_per_hour=len(false_alarms) * SECONDS_PER_HOUR / fine_s if fine_s else None,
    )


def _nearest_picture(seconds: float) -> int:
    return int(seconds / PICTURE_S + 0.5) * PICTURE_S


def _judged(pictures: Sequence[TrialPicture], limit: float) -> Iterator[_Judged]:
    """Takes out the pictures that never go to the model, so that they split nothing."""
    for position, picture in enumerate(pictures):
        if picture.skipped or picture.left_out or picture.label is None:
            continue

        scores = picture.scores or {}
        seen = frozenset(kind for kind, score in scores.items() if score >= limit)

        yield _Judged(position, picture.at_s, picture.label, picture.scores is not None, seen)


def _problem_runs(
    judged: Sequence[_Judged], persistence_s: int
) -> Iterator[tuple[DetectionKind, list[_Judged]]]:
    """Pictures in a row with the same problem as label. A long gap in time splits them."""
    run: list[_Judged] = []

    for picture in judged:
        if run and (picture.label != run[-1].label or _is_apart(run[-1], picture, persistence_s)):
            yield from _with_kind(run)
            run = []

        run.append(picture)

    yield from _with_kind(run)


def _with_kind(run: list[_Judged]) -> Iterator[tuple[DetectionKind, list[_Judged]]]:
    if run and isinstance(run[0].label, DetectionKind):
        yield run[0].label, run


def _is_apart(earlier: _Judged, later: _Judged, persistence_s: int) -> bool:
    return later.at_s - earlier.at_s > max_gap_s(persistence_s, PICTURE_S)


def _failure(kind: DetectionKind, run: Sequence[_Judged], persistence_s: int) -> Failure:
    checked = [picture for picture in run if picture.is_checked]
    others = Counter(seen for picture in checked for seen in picture.seen if seen is not kind)
    # Only its own pictures count: a false alarm just before it doesn't find it.
    alert = next(
        (
            picture
            for sighting in _sightings(checked, kind, persistence_s)
            if (picture := _alert(sighting, kind, persistence_s)) is not None
        ),
        None,
    )

    return Failure(
        kind=kind,
        pictures=tuple(picture.position for picture in run),
        checked=len(checked),
        recognised=sum(kind in picture.seen for picture in checked),
        other_kinds=dict(others),
        delay_s=alert.at_s - run[0].at_s if alert else None,
    )


def _false_alarms(
    judged: Sequence[_Judged], kind: DetectionKind, persistence_s: int
) -> Iterator[FalseAlarm]:
    """One per unbroken run in which detection sees a problem that the labels don't name."""
    elsewhere: list[_Judged] = []
    stretches = [elsewhere]

    for picture in judged:
        if picture.label is kind:
            elsewhere = []
            stretches.append(elsewhere)
        else:
            elsewhere.append(picture)

    for stretch in stretches:
        checked = [picture for picture in stretch if picture.is_checked]

        for sighting in _sightings(checked, kind, persistence_s):
            if _alert(sighting, kind, persistence_s) is None:
                continue

            first, last = sighting[0].position, sighting[-1].position
            between = [picture for picture in stretch if first <= picture.position <= last]

            yield FalseAlarm(
                kind=kind,
                pictures=tuple(picture.position for picture in between),
                not_checked=sum(not picture.is_checked for picture in between),
            )


def _sightings(
    checked: Sequence[_Judged], kind: DetectionKind, persistence_s: int
) -> Iterator[list[_Judged]]:
    """Unbroken runs of checked pictures in which detection sees this problem."""
    run: list[_Judged] = []

    for picture in checked:
        if run and (kind not in picture.seen or _is_apart(run[-1], picture, persistence_s)):
            yield run
            run = []

        if kind in picture.seen:
            run.append(picture)

    if run:
        yield run


def _alert(sighting: Sequence[_Judged], kind: DetectionKind, persistence_s: int) -> _Judged | None:
    """The picture at which the live alert rule fires."""
    seen: list[Seen] = []

    for picture in sighting:
        seen.append(Seen(picture.at_s, frozenset(str(found) for found in picture.seen)))

        if streak(seen, kind, persistence_s=persistence_s, interval_s=PICTURE_S):
            return picture

    return None

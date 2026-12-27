"""The arithmetic of the detector: thresholds, persistence and trial figures. No I/O."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta

from filamentry.ai.contracts import DetectionKind, Sensitivity

# The confidence a finding needs. A single frame never raises anything, whatever its score.
THRESHOLDS = {Sensitivity.LOW: 0.85, Sensitivity.NORMAL: 0.7, Sensitivity.HIGH: 0.5}
MIN_FRAMES = 2
# How often a running print is looked at. Not a setting (docs/design/D7.md).
LOOK_INTERVAL_S = 30
# The model gets the time of "Give up after", but never more than this.
LONGEST_WAIT_S = 60
# So many looks in a row without an answer make "Not checking since 18:24".
UNANSWERED_IN_A_ROW = 3
SECONDS_PER_HOUR = 3600


def reached(scores: Mapping[str, float], sensitivity: Sensitivity) -> list[str]:
    """The kinds with a score at or above the limit, which is the lowest one that counts."""
    return [kind for kind, score in scores.items() if score >= THRESHOLDS[sensitivity]]


@dataclass(frozen=True)
class Seen:
    """One checked frame: when it was taken and which kinds it showed."""

    offset_s: float
    kinds: frozenset[str]


def max_gap_s(persistence_s: int, interval_s: int) -> int:
    """Frames further apart than this are not one continuous observation."""
    return persistence_s + 3 * interval_s


def streak(
    frames: Sequence[Seen], kind: str, *, persistence_s: int, interval_s: int
) -> list[int] | None:
    """Positions of the unbroken run of ``kind`` ending at the newest frame, when it persisted.

    ``frames`` are checked frames, oldest first.
    """
    positions: list[int] = []

    for position in range(len(frames) - 1, -1, -1):
        if kind not in frames[position].kinds:
            break

        newer = frames[positions[-1]] if positions else None

        if newer and newer.offset_s - frames[position].offset_s > max_gap_s(
            persistence_s, interval_s
        ):
            break

        positions.append(position)

    if len(positions) < MIN_FRAMES:
        return None

    span = timedelta(seconds=frames[positions[0]].offset_s - frames[positions[-1]].offset_s)

    if span.total_seconds() < persistence_s:
        return None

    return positions[::-1]


@dataclass(frozen=True)
class TrialFrameResult:
    offset_s: int
    expected: str | None  # None: a fine frame
    checked: bool
    found: frozenset[str]


@dataclass(frozen=True)
class TrialFigures:
    """None means there was nothing to measure it on, which is not the same as 0."""

    problem_frames: int
    missed_frames: int | None
    fine_hours: float
    false_alarms: int
    false_alarms_per_hour: float | None
    episodes: int
    episodes_without_alarm: int
    mean_delay_s: float | None
    frames_not_checked: int


def _alarms(
    frames: Sequence[TrialFrameResult], *, persistence_s: int, interval_s: int
) -> list[tuple[int, str]]:
    """Where the live rule would have raised an alarm: (position, kind), once per streak."""
    alarms: list[tuple[int, str]] = []
    checked = [(position, frame) for position, frame in enumerate(frames) if frame.checked]
    seen = [Seen(frame.offset_s, frame.found) for _, frame in checked]

    for kind in DetectionKind:
        raised = False

        for index, (position, frame) in enumerate(checked):
            if kind not in frame.found:
                raised = False
                continue

            found = streak(
                seen[: index + 1], kind, persistence_s=persistence_s, interval_s=interval_s
            )

            if found and not raised:
                alarms.append((position, str(kind)))
                raised = True

    return alarms


def _episodes(frames: Sequence[TrialFrameResult]) -> list[tuple[int, int, str]]:
    """Unbroken stretches of frames labelled with one problem: (first, last, kind)."""
    episodes: list[tuple[int, int, str]] = []

    for position, frame in enumerate(frames):
        if frame.expected is None:
            continue

        if episodes and episodes[-1][1] == position - 1 and episodes[-1][2] == frame.expected:
            episodes[-1] = (episodes[-1][0], position, frame.expected)
        else:
            episodes.append((position, position, frame.expected))

    return episodes


def trial_figures(
    frames: Sequence[TrialFrameResult], *, persistence_s: int, interval_s: int
) -> TrialFigures:
    """``frames`` are in time order; each stands for ``interval_s`` seconds of printing."""
    problems = [frame for frame in frames if frame.checked and frame.expected is not None]
    fine = [frame for frame in frames if frame.checked and frame.expected is None]
    alarms = _alarms(frames, persistence_s=persistence_s, interval_s=interval_s)
    false_alarms = sum(frames[position].expected != kind for position, kind in alarms)
    fine_hours = len(fine) * interval_s / SECONDS_PER_HOUR
    episodes = _episodes(frames)
    delays = []

    for first, last, kind in episodes:
        raised = [
            position for position, found in alarms if found == kind and first <= position <= last
        ]

        if raised:
            delays.append(frames[raised[0]].offset_s - frames[first].offset_s)

    return TrialFigures(
        problem_frames=len(problems),
        missed_frames=(
            sum(frame.expected not in frame.found for frame in problems) if problems else None
        ),
        fine_hours=fine_hours,
        false_alarms=false_alarms,
        false_alarms_per_hour=false_alarms / fine_hours if fine_hours else None,
        episodes=len(episodes),
        episodes_without_alarm=len(episodes) - len(delays),
        mean_delay_s=sum(delays) / len(delays) if delays else None,
        frames_not_checked=sum(not frame.checked for frame in frames),
    )

"""What the search for start times works on: runs as jobs, and partial plans as steps.

Everything is in seconds since the epoch, and sets of jobs are bit masks.
"""

from dataclasses import dataclass
from enum import Enum
from typing import NamedTuple

from filamentry.planner.engine.calendar import Block, Calendar


@dataclass(frozen=True)
class Job:
    """A run as the timeline sees it. Sets of jobs are bit masks; ``bit`` is this job's own."""

    run_id: str
    bit: int
    duration: int
    waits_for: int  # jobs that must be off the bed first
    release: int  # never starts before this
    pinned_start: int | None
    no_overnight_running: bool
    no_overnight_swaps: bool
    spools: frozenset[int]


@dataclass(frozen=True)
class Review:
    """A pending fit gate that takes time after its last test came off the bed."""

    tests: int
    dependents: int
    length: int


@dataclass(frozen=True)
class Due:
    jobs: int
    at: int
    hard: bool


@dataclass(frozen=True)
class OnBed:
    """The running print: finished from the start, but still to be taken off."""

    bit: int
    finish: int
    no_overnight_swaps: bool


@dataclass(frozen=True)
class Timing:
    jobs: tuple[Job, ...]
    start: int
    on_bed: OnBed | None
    calendar: Calendar
    handling: int
    cooling: int
    loading: int
    prefer_daytime_finish: bool
    reviews: tuple[Review, ...]
    dues: tuple[Due, ...]
    slot_count: int
    loaded: frozenset[int]
    track_spools: bool


class Aim(Enum):
    FASTEST = "fastest"
    VISITS = "visits"
    LOADS = "loads"


class Limits(NamedTuple):
    """Partial plans beyond these cannot win any more."""

    late: int
    nights: int
    finish: int
    visits: int | None = None


class Step:
    """A partial plan: one more run after ``parent``."""

    __slots__ = (
        "done",
        "finish",
        "job",
        "last",
        "late",
        "loaded",
        "loads",
        "nights",
        "parent",
        "removal",
        "reviewed",
        "start",
        "visits",
        "window",
    )

    def __init__(
        self,
        *,
        parent: Step | None,
        job: Job | None,
        removal: Block | None,
        start: int,
        finish: int,
        done: int,
        last: int,
        late: int,
        nights: int,
        visits: int,
        window: int,
        reviewed: tuple[int, ...],
        loaded: frozenset[int],
        loads: int,
    ) -> None:
        self.parent = parent
        self.job = job
        self.removal = removal  # of the print before this one
        self.start = start
        self.finish = finish
        self.done = done
        self.last = last  # which kind of run is on the bed, 0 for none
        self.late = late
        self.nights = nights
        self.visits = visits
        self.window = window  # the operator window of the latest visit
        self.reviewed = reviewed  # per review: when its dependents may start, 0 when no matter
        self.loaded = loaded  # spools in a slot that later runs still need
        self.loads = loads


@dataclass(frozen=True)
class Timeline:
    """A finished plan: the steps in order and the removal of the last print."""

    steps: tuple[Step, ...]
    last_removal: Block
    late: int
    nights: int
    visits: int
    finish: int
    loads: int


@dataclass(frozen=True)
class SearchOutcome:
    timelines: tuple[Timeline, ...]
    complete: bool  # nothing that could win was thrown away


def twins(timing: Timing) -> dict[int, int]:
    """Runs the timeline cannot tell apart go in a fixed order: copies would multiply the work."""
    twin_before: dict[int, int] = {}
    latest: dict[object, int] = {}

    for job in timing.jobs:
        look = (
            job.duration,
            job.waits_for,
            job.release,
            job.pinned_start,
            job.no_overnight_running,
            job.no_overnight_swaps,
            job.spools if timing.track_spools else None,
            tuple(other.bit for other in timing.jobs if other.waits_for & job.bit),
            tuple(bool(due.jobs & job.bit) for due in timing.dues),
            tuple(
                (bool(review.tests & job.bit), bool(review.dependents & job.bit))
                for review in timing.reviews
            ),
        )
        twin_before[job.bit] = latest.get(look, 0)
        latest[look] = job.bit

    return twin_before


def kinds(timing: Timing) -> dict[int, int]:
    """Runs of one kind are interchangeable while they are on the bed."""
    kinds: dict[object, int] = {}
    kind_of: dict[int, int] = {}

    for job in timing.jobs:
        look = (
            job.no_overnight_swaps,
            tuple(bool(due.jobs & job.bit) for due in timing.dues),
            tuple(bool(review.tests & job.bit) for review in timing.reviews),
        )
        kind_of[job.bit] = kinds.setdefault(look, len(kinds))

    return kind_of

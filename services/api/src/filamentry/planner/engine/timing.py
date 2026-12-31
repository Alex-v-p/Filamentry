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
    place: int | None = None  # the nth to start, counted from 1
    goes_first: bool = False  # of the project the owner wants first
    waits_for_slice: bool = False
    accepted_place: int | None = None
    order: int = 0  # the lowest goes first between equals
    # Jobs this one stays behind in a search that follows the accepted plan. It says nothing about
    # whether the job could go, so the rules about whose turn it is don't look at it.
    kept_behind: int = 0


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
    at_finish: bool = False  # the end of the print counts, not when it is off the bed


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
    swap_first: bool = False  # the first start follows a whole swap, although nothing prints now
    one_swap: bool = False  # a print is taken off right before the next one starts, never earlier
    count_loads: bool = True
    count_order: bool = False  # lower numbers go first between plans that are equal in all else


class Aim(Enum):
    FASTEST = "fastest"
    VISITS = "visits"
    DETAILS = "details"  # fewest loads, then nearest to the accepted plan, then lowest numbers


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
        "moved",
        "nights",
        "order",
        "others_from",
        "parent",
        "removal",
        "reviewed",
        "start",
        "visits",
        "window",
        "work_left",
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
        work_left: int,
        last: int,
        late: int,
        nights: int,
        visits: int,
        window: int,
        reviewed: tuple[int, ...],
        loaded: frozenset[int],
        loads: int,
        moved: int = 0,
        order: tuple[int, ...] = (),
        others_from: int | None = None,
    ) -> None:
        self.parent = parent
        self.job = job
        self.removal = removal  # of the print before this one
        self.start = start
        self.finish = finish
        self.done = done
        self.work_left = work_left  # remaining print, handling and cooling seconds
        self.last = last  # which kind of run is on the bed, 0 for none
        self.late = late
        self.nights = nights
        self.visits = visits
        self.window = window  # the operator window of the latest visit
        self.reviewed = reviewed  # per review: when its dependents may start, 0 when no matter
        self.loaded = loaded  # spools in a slot that later runs still need
        self.loads = loads
        self.moved = moved  # runs with another place than in the accepted plan
        self.order = order  # the numbers of the runs so far, when their order counts
        # From here on a run of the first project could go, so others may not. None: no such run.
        self.others_from = others_from

    @property
    def details(self) -> tuple[int, int, tuple[int, ...]]:
        return (self.loads, self.moved, self.order)


@dataclass(frozen=True)
class Timeline:
    """A finished plan: the steps in order and the removal of the last print."""

    steps: tuple[Step, ...]
    last_removal: Block
    late: int
    nights: int
    visits: int
    finish: int
    moved: int
    order: tuple[int, ...]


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
            job.place,
            job.goes_first,
            job.waits_for_slice,
            job.accepted_place,
            job.kept_behind,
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

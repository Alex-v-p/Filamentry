"""Finds the best order and start times on one printer.

The search goes run by run. After k runs it keeps, per set of finished runs, only the partial
plans that could still win: a partial plan that is no worse on every count and ends no later can
copy whatever the other one does next, because waiting is always allowed. As long as nothing else
is thrown away, the outcome is exact. When the budget gets tight, only the most promising partial
plans are kept and the outcome says that it is not complete.

Which spool a run uses only matters here when loading takes time or when loads are counted.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from enum import Enum
from itertools import combinations
from typing import NamedTuple

from filamentry.planner.engine.calendar import AttendedHours, Block, Calendar
from filamentry.planner.engine.meter import Meter

# Even without budget this many partial plans go on, so that a plan is usually found.
_NARROWEST_SEARCH = 24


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
        "reviewed",
        "removal",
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


class TimelineSearch:
    def __init__(self, timing: Timing, aim: Aim, meter: Meter, limits: Limits | None = None):
        self._timing = timing
        self._aim = aim
        self._meter = meter
        self._limits = limits
        self._calendar = timing.calendar
        self._all = sum(job.bit for job in timing.jobs)
        self._twin_before = _twins(timing)
        self._kind = _kinds(timing)
        self._work_left: dict[int, int] = {}
        self._still_needed: dict[int, frozenset[int]] = {}

    def run(self) -> SearchOutcome:
        frontier = [self._root()]
        complete = True
        job_count = len(self._timing.jobs)

        for depth in range(job_count):
            width = self._width(job_count - depth)

            if len(frontier) > width:
                frontier = sorted(frontier, key=self._promise)[:width]
                complete = False

            following: dict[tuple[int, int, frozenset[int]], list[Step]] = {}

            for number, step in enumerate(frontier):
                if number >= _NARROWEST_SEARCH and self._meter.exhausted:
                    complete = False
                    break

                self._extend(step, following)

            frontier = [step for steps in following.values() for step in steps]

        timelines = [timeline for step in frontier if (timeline := self._finished(step))]

        return SearchOutcome(tuple(timelines), complete)

    # --- Breadth ---------------------------------------------------------------------------------

    def _width(self, layers_left: int) -> int:
        """Spread what is left of the budget over the layers that are left."""
        steps_per_layer = self._meter.remaining // layers_left

        return max(_NARROWEST_SEARCH, 2 * steps_per_layer // (layers_left + 1))

    def _promise(self, step: Step) -> tuple[int, ...]:
        expected = step.finish + self._work_after(step.done)

        if self._aim is Aim.FASTEST:
            return (step.late, step.nights, expected, step.done)

        if self._aim is Aim.VISITS:
            return (step.visits, expected, step.late, step.nights, step.done)

        return (step.loads, step.visits, expected, step.done)

    def _work_after(self, done: int) -> int:
        """Printing and removing that is certainly still to come."""
        known = self._work_left.get(done)

        if known is None:
            between = self._timing.handling + self._timing.cooling
            known = sum(job.duration + between for job in self._timing.jobs if not job.bit & done)
            self._work_left[done] = known

        return known

    # --- One more run ----------------------------------------------------------------------------

    def _root(self) -> Step:
        on_bed = self._timing.on_bed
        done = on_bed.bit if on_bed else 0

        return Step(
            parent=None,
            job=None,
            removal=None,
            start=self._timing.start,
            finish=max(on_bed.finish, self._timing.start) if on_bed else self._timing.start,
            done=done,
            last=done,
            late=0,
            nights=0,
            visits=0,
            window=-1,
            reviewed=(0,) * len(self._timing.reviews),
            loaded=self._timing.loaded & self._needed_after(done),
            loads=0,
        )

    def _extend(
        self, step: Step, following: dict[tuple[int, int, frozenset[int]], list[Step]]
    ) -> None:
        jobs = [
            job
            for job in self._timing.jobs
            if not job.bit & step.done
            and not job.waits_for & ~step.done
            and not self._twin_before[job.bit] & ~step.done
        ]

        for removal, late, window, visits in self._removals(step):
            reviewed = self._reviews_after(step, removal)
            ready = removal.end if removal else step.finish

            for job in jobs:
                not_before = max(job.release, *self._review_ends(job, reviewed), 0)

                for loaded, loads in self._loadings(step, job):
                    lead = loads * self._timing.loading

                    for start, start_window, night in self._starts(
                        job, ready, not_before, lead, window
                    ):
                        self._meter.spend()
                        self._offer(
                            following,
                            step,
                            job,
                            removal=removal,
                            start=start,
                            late=late,
                            nights=step.nights + night,
                            visits=visits + (start_window != window),
                            window=start_window,
                            reviewed=reviewed,
                            loaded=loaded,
                            loads=step.loads + loads,
                        )

    def _removals(self, step: Step) -> Iterator[tuple[Block | None, int, int, int]]:
        """Ways to take the last print off: (block, seconds late, window, visits so far).

        As early as possible is best for everything but the number of visits. To save one, the
        print can wait on the bed until the window in which the next one starts.
        """
        if not step.last:
            yield None, step.late, step.window, step.visits
            return

        hours = self._hours_on_bed(step)
        ready = step.finish + self._timing.cooling
        first = hours.fit(ready, self._timing.handling)

        if first is None:
            return

        blocks = [first]

        if self._aim is not Aim.FASTEST and first.window != step.window:
            blocks += self._later_removals(hours, ready, first.window)

        for block in blocks:
            late = self._late_after(step, block.end)

            if late is not None:
                yield block, late, block.window, step.visits + (block.window != step.window)

    def _later_removals(self, hours: AttendedHours, ready: int, after: int) -> Iterator[Block]:
        limit = self._limits.finish if self._limits else self._calendar.horizon_end

        for window in range(after + 1, len(self._calendar.windows)):
            if self._calendar.windows[window].begin > limit:
                return

            block = hours.fit_in_window(window, ready, self._timing.handling)

            if block is not None:
                yield block

    def _starts(
        self, job: Job, ready: int, not_before: int, lead: int, window: int
    ) -> Iterator[tuple[int, int, int]]:
        """Useful starts: (instant, operator window, 1 for a night finish)."""
        hours = self._calendar.attended_hours(no_overnight_swaps=job.no_overnight_swaps)
        latest = self._latest_start(job)
        every_window = self._aim is not Aim.FASTEST
        found_any = False

        for index in range(hours.index_at(max(ready, not_before)), len(hours.segments)):
            segment = hours.segments[index]

            if segment.begin > latest:
                return

            earliest = max(max(segment.begin, ready) + lead, not_before)
            until = min(segment.end, latest)
            start = self._settle(job, earliest, until, daytime=False)

            if start is None:
                continue

            night = self._is_night_finish(start + job.duration)

            if every_window or not found_any:
                found_any = True
                yield start, segment.window, night

            if night:
                by_day = self._settle(job, start, until, daytime=True)

                if by_day is None:
                    continue

                yield by_day, segment.window, 0

            if not every_window:
                return

    def _latest_start(self, job: Job) -> int:
        latest = self._calendar.horizon_end

        if job.pinned_start is not None:
            latest = min(latest, job.pinned_start)

        return latest

    def _settle(self, job: Job, earliest: int, latest: int, *, daytime: bool) -> int | None:
        """The first instant from ``earliest`` that respects the pin and the nights."""
        start = earliest if job.pinned_start is None else max(earliest, job.pinned_start)

        while start <= latest:
            if job.no_overnight_running:
                sleep = self._calendar.sleep_during(start, start + job.duration)

                if sleep is not None:
                    start = sleep.end
                    continue

            if daytime:
                sleep = self._calendar.sleep_at(start + job.duration)

                if sleep is not None:
                    start = sleep.end - job.duration
                    continue

            return start

        return None

    def _is_night_finish(self, finish: int) -> int:
        if not self._timing.prefer_daytime_finish:
            return 0

        return int(self._calendar.sleep_at(finish) is not None)

    # --- Reviews, deadlines and spools -----------------------------------------------------------

    def _reviews_after(self, step: Step, removal: Block | None) -> tuple[int, ...]:
        if removal is None or not self._timing.reviews:
            return step.reviewed

        ends = list(step.reviewed)
        on_bed = self._bit_on_bed(step)

        for index, review in enumerate(self._timing.reviews):
            if on_bed & review.tests and not review.tests & ~step.done:
                block = self._calendar.attended.fit(removal.end, review.length)
                ends[index] = block.end if block else self._calendar.horizon_end + 1

        return tuple(ends)

    def _review_ends(self, job: Job, reviewed: tuple[int, ...]) -> Iterator[int]:
        yield 0

        for index, review in enumerate(self._timing.reviews):
            if review.dependents & job.bit:
                yield reviewed[index]

    def _late_after(self, step: Step, removed_at: int) -> int | None:
        """Seconds late so far, or None when a hard deadline is missed."""
        late = step.late
        on_bed = self._bit_on_bed(step)

        for due in self._timing.dues:
            if not on_bed & due.jobs or due.jobs & ~step.done or removed_at <= due.at:
                continue

            if due.hard:
                return None

            late += removed_at - due.at

        return late

    def _misses_hard_deadline(self, finish: int, done: int) -> bool:
        for due in self._timing.dues:
            if not due.hard:
                continue

            left = [job for job in self._timing.jobs if job.bit & due.jobs & ~done]

            if left and finish + self._timing.handling + sum(j.duration for j in left) > due.at:
                return True

        return False

    def _loadings(self, step: Step, job: Job) -> Iterator[tuple[frozenset[int], int]]:
        """Spools that stay loaded for later runs, and how many had to be loaded for this one."""
        if not self._timing.track_spools:
            yield step.loaded, 0
            return

        loads = len(job.spools - step.loaded)
        needed = self._needed_after(step.done | job.bit)
        others = sorted((step.loaded - job.spools) & needed)
        room = self._timing.slot_count - len(job.spools)
        stays = job.spools & needed

        if len(others) <= room:
            yield stays | frozenset(others), loads
            return

        for kept in combinations(others, max(room, 0)):
            yield stays | frozenset(kept), loads

    def _needed_after(self, done: int) -> frozenset[int]:
        known = self._still_needed.get(done)

        if known is None:
            waiting = [job.spools for job in self._timing.jobs if not job.bit & done]
            known = frozenset().union(*waiting) if self._timing.track_spools else frozenset()
            self._still_needed[done] = known

        return known

    def _bit_on_bed(self, step: Step) -> int:
        if step.job is not None:
            return step.job.bit

        return self._timing.on_bed.bit if self._timing.on_bed else 0

    def _hours_on_bed(self, step: Step) -> AttendedHours:
        if step.job is not None:
            quiet = step.job.no_overnight_swaps
        else:
            quiet = self._timing.on_bed is not None and self._timing.on_bed.no_overnight_swaps

        return self._calendar.attended_hours(no_overnight_swaps=quiet)

    # --- Keeping only what can still win ---------------------------------------------------------

    def _offer(
        self,
        following: dict[tuple[int, int, frozenset[int]], list[Step]],
        parent: Step,
        job: Job,
        *,
        removal: Block | None,
        start: int,
        late: int,
        nights: int,
        visits: int,
        window: int,
        reviewed: tuple[int, ...],
        loaded: frozenset[int],
        loads: int,
    ) -> None:
        finish = start + job.duration
        done = parent.done | job.bit

        if self._is_hopeless(late, nights, visits, finish, done):
            return

        if reviewed:
            reviewed = tuple(end if end > finish else 0 for end in reviewed)

        rivals = following.setdefault((done, self._kind[job.bit], loaded), [])
        candidate = Step(
            parent=parent,
            job=job,
            removal=removal,
            start=start,
            finish=finish,
            done=done,
            last=job.bit,
            late=late,
            nights=nights,
            visits=visits,
            window=window,
            reviewed=reviewed,
            loaded=loaded,
            loads=loads,
        )

        if any(self._beats(rival, candidate) for rival in rivals):
            return

        rivals[:] = [rival for rival in rivals if not self._beats(candidate, rival)]
        rivals.append(candidate)

    def _is_hopeless(self, late: int, nights: int, visits: int, finish: int, done: int) -> bool:
        if self._timing.dues and self._misses_hard_deadline(finish, done):
            return True

        limits = self._limits

        if limits is None:
            return False

        # Lateness and nights are ranked in that order: fewer seconds late may cost a night.
        if (late, nights) > (limits.late, limits.nights) and late >= limits.late:
            return True

        if limits.visits is not None and visits > limits.visits:
            return True

        return finish + self._work_after(done) > limits.finish

    def _beats(self, one: Step, other: Step) -> bool:
        """Whether ``one`` is at least as good as ``other``, whatever comes next."""
        if one.finish > other.finish or one.late > other.late or one.nights > other.nights:
            return False

        if any(mine > theirs for mine, theirs in zip(one.reviewed, other.reviewed, strict=True)):
            return False

        if self._aim is Aim.FASTEST:
            return True

        # In another window ``one`` may need one more visit to follow ``other``.
        if one.visits + (one.window != other.window) > other.visits:
            return False

        return self._aim is Aim.VISITS or one.loads <= other.loads

    # --- The end ---------------------------------------------------------------------------------

    def _finished(self, step: Step) -> Timeline | None:
        hours = self._hours_on_bed(step)
        removal = hours.fit(step.finish + self._timing.cooling, self._timing.handling)

        if removal is None:
            return None

        late = self._late_after(step, removal.end)
        visits = step.visits + (removal.window != step.window)

        if late is None:
            return None

        if self._limits and self._limits.visits is not None and visits > self._limits.visits:
            return None

        steps: list[Step] = []
        current: Step | None = step

        while current is not None and current.job is not None:
            steps.append(current)
            current = current.parent

        return Timeline(
            steps=tuple(reversed(steps)),
            last_removal=removal,
            late=late,
            nights=step.nights,
            visits=visits,
            finish=step.finish,
            loads=step.loads,
        )


def _twins(timing: Timing) -> dict[int, int]:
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


def _kinds(timing: Timing) -> dict[int, int]:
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

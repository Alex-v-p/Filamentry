"""Finds the best order and start times on one printer.

The search goes run by run. After k runs it keeps, per set of finished runs, only the partial
plans that could still win: a partial plan that is no worse on every count and ends no later can
copy whatever the other one does next, because waiting is always allowed. As long as nothing else
is thrown away, the outcome is exact. When the budget gets tight, only the most promising partial
plans are kept and the outcome says that it is not complete.

Which spool a run uses only matters here when loading takes time or when loads are counted.
"""

from filamentry.planner.engine.calendar import Block
from filamentry.planner.engine.meter import Meter
from filamentry.planner.engine.moves import Moves
from filamentry.planner.engine.timing import (
    Aim,
    Job,
    Limits,
    SearchOutcome,
    Step,
    Timeline,
    Timing,
    kinds,
    twins,
)

# Even without budget this many partial plans go on, so that a plan is usually found.
_NARROWEST_SEARCH = 24


class TimelineSearch:
    def __init__(self, timing: Timing, aim: Aim, meter: Meter, limits: Limits | None = None):
        self._timing = timing
        self._aim = aim
        self._meter = meter
        self._limits = limits
        self._moves = Moves(timing, aim, limits)
        self._all = sum(job.bit for job in timing.jobs)
        self._twin_before = twins(timing)
        self._kind = kinds(timing)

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
        expected = step.finish + self._moves.work_after(step.done)

        if self._aim is Aim.FASTEST:
            return (step.late, step.nights, expected, step.done)

        if self._aim is Aim.VISITS:
            return (step.visits, expected, step.late, step.nights, step.done)

        return (step.loads, step.visits, expected, step.done)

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
            loaded=self._timing.loaded & self._moves.needed_after(done),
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

        for removal, late, window, visits in self._moves.removals(step):
            reviewed = self._moves.reviews_after(step, removal)
            ready = removal.end if removal else step.finish

            for job in jobs:
                not_before = max(job.release, *self._moves.review_ends(job, reviewed), 0)

                for loaded, loads in self._moves.loadings(step, job):
                    lead = loads * self._timing.loading

                    for start, start_window, night in self._moves.starts(
                        step, job, ready, not_before, lead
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
        if self._timing.dues and self._moves.misses_hard_deadline(finish, done):
            return True

        limits = self._limits

        if limits is None:
            return False

        # Lateness and nights are ranked in that order: fewer seconds late may cost a night.
        if (late, nights) > (limits.late, limits.nights) and late >= limits.late:
            return True

        if limits.visits is not None and visits > limits.visits:
            return True

        return finish + self._moves.work_after(done) > limits.finish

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
        hours = self._moves.hours_on_bed(step)
        removal = hours.fit(step.finish + self._timing.cooling, self._timing.handling)

        if removal is None:
            return None

        late = self._moves.late_after(step, removal.end)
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

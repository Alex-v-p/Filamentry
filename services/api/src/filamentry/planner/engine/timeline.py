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
from filamentry.planner.engine.turns import Turns

# Small searches can finish a narrow layer even with a tiny step allowance. Larger ones
# start with a single path and use a strict work limit for improvements.
_SMALL_SEARCH = 12
_NARROWEST_SEARCH = 24


class TimelineSearch:
    """``to_beat`` is (seconds late, night finishes, finish) of a plan that was found already.

    With it the search also tries later windows than the first possible one, when a project goes
    first: finishing later can leave more room to the runs that don't.
    """

    def __init__(
        self,
        timing: Timing,
        aim: Aim,
        meter: Meter,
        limits: Limits | None = None,
        to_beat: tuple[int, int, int] | None = None,
    ) -> None:
        self._timing = timing
        self._aim = aim
        self._meter = meter
        self._limits = limits
        self._to_beat = to_beat
        self._skipped = False
        self._try_later = to_beat is not None
        self._large = len(timing.jobs) > _SMALL_SEARCH
        self._moves = Moves(timing, aim, limits)
        self._turns = Turns(timing, self._moves)
        self._count_order = timing.count_order and aim is Aim.DETAILS
        self._twin_before = twins(timing)
        self._kind = kinds(timing)
        distinct = sum(
            job.place is None and not self._twin_before[job.bit] for job in timing.jobs
        )
        # Estimate branches along a path. Many copies of a few distinct jobs can
        # still be searched exactly without cutting the later window choices.
        self._many_orders = distinct * len(timing.jobs) > _SMALL_SEARCH**2

    def run(self) -> SearchOutcome:
        seed = None
        if self._large and self._aim is Aim.FASTEST and not self._try_later:
            seed = self._greedy()
            if seed is not None:
                self._to_beat = (seed.late, seed.nights, seed.finish)

        outcome = self._improve()
        if seed is None or outcome.complete:
            return outcome

        return SearchOutcome((*outcome.timelines, seed), complete=False)

    def _greedy(self) -> Timeline | None:
        """Prefer a print that leaves the bed ready just as a swap becomes possible."""
        # A first path has a small allowance even when its share of the improvement
        # budget is tiny (previews, or trying the accepted order). It shares the clock.
        count = len(self._timing.jobs)
        allowance = count * (count + 1) + 1
        meter = self._meter
        if meter.max_steps - meter.steps < allowance:
            meter = meter.aside(allowance)

        step = self._root()
        for _ in self._timing.jobs:
            choices: dict[tuple[int, int, frozenset[int]], list[Step]] = {}
            if not self._extend(step, choices, meter):
                return None

            options = (option for group in choices.values() for option in group)
            chosen = min(options, key=self._idle, default=None)
            if chosen is None:
                return None
            step = chosen

        return self._finished(step)

    def _idle(self, step: Step) -> tuple[int, ...]:
        expected = self._free_bed(step) + step.work_left

        return (step.late, step.nights, expected, step.moved, step.finish)

    def _free_bed(self, step: Step) -> int:
        removal = self._moves.hours_on_bed(step).fit(
            step.finish + self._timing.cooling, self._timing.handling
        )

        return removal.end if removal else self._timing.calendar.horizon_end + self._moves.between

    def _improve(self) -> SearchOutcome:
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

                if not self._extend(step, following, self._meter):
                    if depth + 1 < job_count:
                        return SearchOutcome((), complete=False)

                    # Other branches may already have placed the last plate.
                    complete = False
                    break

            frontier = [step for steps in following.values() for step in steps]

        timelines = [timeline for step in frontier if (timeline := self._finished(step))]

        return SearchOutcome(tuple(timelines), complete and not self._skipped)

    # --- Breadth ---------------------------------------------------------------------------------

    def _width(self, layers_left: int) -> int:
        """Spread what is left of the budget over the layers that are left."""
        steps_per_layer = self._meter.remaining // layers_left

        width = 2 * steps_per_layer // (layers_left + 1)
        if self._many_orders:
            # Searches for fewer visits try several windows for each job.
            if self._aim is not Aim.FASTEST or self._try_later:
                width //= 3
            return max(1, width)

        return max(_NARROWEST_SEARCH, width)

    def _promise(self, step: Step) -> tuple[int, ...]:
        expected = step.finish + step.work_left

        if self._aim is Aim.FASTEST:
            return (step.late, step.nights, expected, step.done)

        if self._aim is Aim.VISITS:
            if self._large and self._timing.prefer_daytime_finish:
                # A start delayed to avoid a night finish may push removal into
                # another visit. Prefer a daytime finish we can still attend.
                end = self._timing.calendar.windows[step.window].end
                another_visit = step.finish + self._moves.between > end
                return (step.visits, another_visit, expected, step.late, step.nights, step.done)

            if self._large and not self._timing.one_swap:
                # A separate removal can add a long wait before the next start.
                # Between equal visit counts, prefer the earlier free bed.
                expected = self._free_bed(step) + step.work_left

            return (step.visits, expected, step.late, step.nights, step.done)

        return (step.loads, step.moved, step.visits, expected, step.done)

    # --- One more run ----------------------------------------------------------------------------

    def _root(self) -> Step:
        on_bed = self._timing.on_bed
        done = on_bed.bit if on_bed else 0

        root = Step(
            parent=None,
            job=None,
            removal=None,
            start=self._timing.start,
            finish=max(on_bed.finish, self._timing.start) if on_bed else self._timing.start,
            done=done,
            work_left=self._moves.total_work,
            last=done,
            late=0,
            nights=0,
            visits=0,
            window=-1,
            reviewed=(0,) * len(self._timing.reviews),
            loaded=self._timing.loaded & self._moves.needed_after(done),
            loads=0,
        )

        if self._turns.is_strict:
            root.others_from = self._turns.others_from(root)

        return root

    def _extend(
        self,
        step: Step,
        following: dict[tuple[int, int, frozenset[int]], list[Step]],
        meter: Meter,
    ) -> bool:
        if meter.tally.stopped_by_clock:
            return False

        jobs = [
            (job, self._turns.start_before(step, job))
            for job in self._turns.candidates(step)
            if not self._twin_before[job.bit] & ~step.done
        ]
        swap = self._moves.swap_before(step)

        for removal, late, window, visits in self._moves.removals(step):
            reviewed = self._moves.reviews_after(step, removal)
            ready = removal.end if removal else step.finish
            takes_off_later = self._timing.one_swap and bool(step.last)

            if takes_off_later:
                ready += self._timing.cooling

            for job, before in jobs:
                not_before = job.release
                if reviewed:
                    not_before = max(not_before, *self._moves.review_ends(job, reviewed))

                for loaded, loads in self._moves.loadings(step, job):
                    lead = swap + loads * self._timing.loading

                    starts = self._moves.starts(
                        step,
                        job,
                        ready,
                        not_before,
                        lead,
                        before=before,
                        every_window=self._try_later,
                    )
                    for index, (start, start_window, night) in enumerate(starts):
                        # Keep the first opportunity and one alternative. An omitted
                        # start costs the proof, even if the order search finishes.
                        if self._many_orders and index >= 2:
                            self._skipped = True
                            break

                        if not meter.spend() and (self._large or meter.tally.stopped_by_clock):
                            return False

                        if takes_off_later:
                            taken_off = self._moves.part_of_the_swap(
                                step, start, lead, start_window
                            )

                            if taken_off is None:
                                continue

                            removal, late = taken_off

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
                            loads=step.loads + (loads if self._timing.count_loads else 0),
                        )

        return True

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
        work_left = parent.work_left - job.duration - self._moves.between

        if self._is_hopeless(late, nights, visits, finish, done, work_left):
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
            work_left=work_left,
            last=job.bit,
            late=late,
            nights=nights,
            visits=visits,
            window=window,
            reviewed=reviewed,
            loaded=loaded,
            loads=loads,
            moved=parent.moved + self._is_moved(parent, job),
            order=(*parent.order, job.order) if self._count_order else (),
        )

        if self._turns.is_strict:
            candidate.others_from = self._turns.others_from(candidate)

        if any(self._beats(rival, candidate) for rival in rivals):
            return

        rivals[:] = [rival for rival in rivals if not self._beats(candidate, rival)]
        rivals.append(candidate)

    def _is_moved(self, parent: Step, job: Job) -> bool:
        if job.accepted_place is None:
            return False

        on_bed = self._timing.on_bed.bit if self._timing.on_bed else 0

        return (parent.done & ~on_bed).bit_count() + 1 != job.accepted_place

    def _is_hopeless(
        self, late: int, nights: int, visits: int, finish: int, done: int, work_left: int
    ) -> bool:
        if self._timing.dues and self._moves.misses_hard_deadline(finish, done):
            return True

        limits = self._limits
        earliest_end = finish + work_left
        if self._large and work_left and (limits is not None or self._to_beat is not None):
            # Even without loading or night rules the next swap may have to wait.
            block = self._timing.calendar.attended.fit(
                finish + self._timing.cooling, self._timing.handling
            )
            if block is None:
                return True
            earliest_end += block.begin - finish - self._timing.cooling

        if self._to_beat is not None and (late, nights, earliest_end) > self._to_beat:
            return True

        if limits is None:
            return False

        # Lateness and nights are ranked in that order: fewer seconds late may cost a night.
        if (late, nights) > (limits.late, limits.nights):
            return True

        if limits.visits is not None and visits > limits.visits:
            return True

        return earliest_end > limits.finish

    def _beats(self, one: Step, other: Step) -> bool:
        """Whether ``one`` is at least as good as ``other``, whatever comes next."""
        if one.finish > other.finish or one.late > other.late or one.nights > other.nights:
            return False

        if any(mine > theirs for mine, theirs in zip(one.reviewed, other.reviewed, strict=True)):
            return False

        if self._turns.is_strict and not _leaves_as_much_room(one, other):
            return False

        if self._aim is Aim.FASTEST:
            return True

        # In another window ``one`` may need one more visit to follow ``other``.
        if one.visits + (one.window != other.window) > other.visits:
            return False

        return self._aim is Aim.VISITS or one.details <= other.details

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
            moved=step.moved,
            order=step.order,
        )


def _leaves_as_much_room(one: Step, other: Step) -> bool:
    """Runs that don't go first may start as late after ``one`` as after ``other``."""
    if one.others_from is None:
        return True

    return other.others_from is not None and one.others_from >= other.others_from

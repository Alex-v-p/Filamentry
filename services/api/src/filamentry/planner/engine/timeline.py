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

# Even without budget this many partial plans go on, so that a plan is usually found.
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
        self._moves = Moves(timing, aim, limits)
        self._turns = Turns(timing, self._moves)
        self._count_order = timing.count_order and aim is Aim.DETAILS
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
        self, step: Step, following: dict[tuple[int, int, frozenset[int]], list[Step]]
    ) -> None:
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
                not_before = max(job.release, *self._moves.review_ends(job, reviewed), 0)

                for loaded, loads in self._moves.loadings(step, job):
                    lead = swap + loads * self._timing.loading

                    for start, start_window, night in self._moves.starts(
                        step,
                        job,
                        ready,
                        not_before,
                        lead,
                        before=before,
                        every_window=self._to_beat is not None,
                    ):
                        self._meter.spend()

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

    def _is_hopeless(self, late: int, nights: int, visits: int, finish: int, done: int) -> bool:
        if self._timing.dues and self._moves.misses_hard_deadline(finish, done):
            return True

        limits = self._limits
        earliest_end = finish + self._moves.work_after(done)

        if self._to_beat is not None and (late, nights, earliest_end) > self._to_beat:
            return True

        if limits is None:
            return False

        # Lateness and nights are ranked in that order: fewer seconds late may cost a night.
        if (late, nights) > (limits.late, limits.nights) and late >= limits.late:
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

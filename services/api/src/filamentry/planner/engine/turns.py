"""Whose turn it is on one printer: pinned places, the project that goes first, a missing slice.

A run of the first project keeps others from starting once it could go itself: the hours and its
own rules allow it, and nothing it waits for is still to come. The same holds the other way round
for a plate that waits for its new slice: as the very next print it only goes when no other run
could start by then.

"Could go" looks at the earliest moment the bed can be free, not at a removal that is put off, and
leaves loading out of it. Waiting on purpose inside a window, only to get round the rule, is not
tried: such a plan would go against what the owner asked for.
"""

from collections.abc import Iterable, Iterator

from filamentry.planner.engine.moves import Moves
from filamentry.planner.engine.timing import Job, Step, Timing


class Turns:
    def __init__(self, timing: Timing, moves: Moves) -> None:
        self._timing = timing
        self._moves = moves
        # These runs all have the same earliest start, regardless of print length.
        self._ordinary = {
            job.bit
            for job in timing.jobs
            if job.release <= timing.start
            and job.pinned_start is None
            and not job.no_overnight_running
            and not job.no_overnight_swaps
            and not timing.reviews
        }
        self._at_place = {job.place: job for job in timing.jobs if job.place is not None}
        self._before_pins: dict[int, int] = {}
        required = 0
        for place, pinned in sorted(self._at_place.items()):
            # Earlier pins occupy places too. Include indirect prerequisites.
            required |= pinned.waits_for
            previous = -1
            while required != previous:
                previous = required
                for job in timing.jobs:
                    if job.bit & required:
                        required |= job.waits_for

            self._before_pins[place] = required
            required |= pinned.bit

        self._on_bed = timing.on_bed.bit if timing.on_bed else 0
        self.first_ones = sum(job.bit for job in timing.jobs if job.goes_first)
        # Without others there is nobody to hold back.
        self.is_strict = 0 < self.first_ones < sum(job.bit for job in timing.jobs)

    def candidates(self, step: Step) -> list[Job]:
        """The runs that this search may try next."""
        jobs = [job for job in self._could_be_next(step) if not job.kept_behind & ~step.done]
        if self._before_pins:
            position = self._next_place(step)
            for place, required in self._before_pins.items():
                # If every remaining place before a pin is spoken for, another
                # job here would make the pin impossible. Apply this before pruning.
                if place > position and (required & ~step.done).bit_count() >= place - position:
                    return [job for job in jobs if job.bit & required]

        return jobs

    def _could_be_next(self, step: Step) -> Iterator[Job]:
        """The runs that may come next, as far as places and waiting go."""
        pinned = self._at_place.get(self._next_place(step))

        if pinned is not None:
            if self._is_free(step, pinned):
                yield pinned
            return

        for job in self._timing.jobs:
            if job.place is None and self._is_free(step, job):
                yield job

    def others_from(self, step: Step) -> int | None:
        """From when a run of the first project could go after this step. None: not at all."""
        if not self.first_ones & ~step.done:
            return None

        is_next = step.job is None
        waiting = (
            job
            for job in self._could_be_next(step)
            if job.goes_first and not (is_next and job.waits_for_slice)
        )

        return self._earliest(step, waiting)

    def start_before(self, step: Step, job: Job) -> int | None:
        """The run has to start before this moment, or not at all here."""
        if job.place is None and self.is_strict and not job.goes_first:
            limit = step.others_from
        else:
            limit = None

        if job.waits_for_slice and step.job is None:
            others = [
                other
                for other in self._timing.jobs
                if not other.waits_for_slice
                and other.place in (None, self._next_place(step))
                and self._is_free(step, other)
            ]
            someone = self._earliest(step, others)

            if someone is not None:
                limit = someone if limit is None else min(limit, someone)

        return limit

    def _is_free(self, step: Step, job: Job) -> bool:
        return not job.bit & step.done and not job.waits_for & ~step.done

    def _next_place(self, step: Step) -> int:
        return (step.done & ~self._on_bed).bit_count() + 1

    def _earliest(self, step: Step, jobs: Iterable[Job]) -> int | None:
        earliest = None
        for job in jobs:
            start = self._moves.earliest_start(step, job)
            # No other job can start before one with no extra restrictions.
            if job.bit in self._ordinary:
                return start

            if start is not None and (earliest is None or start < earliest):
                earliest = start

        return earliest

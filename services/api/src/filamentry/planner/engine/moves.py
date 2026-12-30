"""The useful next moves on one printer: take the last print off, load spools, start a run."""

from collections.abc import Iterator
from itertools import combinations

from filamentry.planner.engine.calendar import AttendedHours, Block
from filamentry.planner.engine.timing import Aim, Job, Limits, Step, Timing


class Moves:
    def __init__(self, timing: Timing, aim: Aim, limits: Limits | None) -> None:
        self._timing = timing
        self._aim = aim
        self._limits = limits
        self._calendar = timing.calendar
        self.between = timing.handling + timing.cooling
        self.total_work = sum(job.duration + self.between for job in timing.jobs)
        self._still_needed: dict[int, frozenset[int]] = {}
        self._spool_users: dict[int, int] = {}

        for job in timing.jobs:
            for spool in job.spools:
                self._spool_users[spool] = self._spool_users.get(spool, 0) | job.bit

    def swap_before(self, step: Step) -> int:
        """Seconds of swapping that belong to the next start."""
        is_first = step.job is None and self._timing.on_bed is None
        is_needed = self._timing.one_swap or (is_first and self._timing.swap_first)

        return self._timing.handling if is_needed else 0

    def hours_to_start(self, step: Step, job: Job) -> AttendedHours:
        """When the job may start. As part of one swap, the print on the bed has a say too."""
        hours = self._calendar.attended_hours(no_overnight_swaps=job.no_overnight_swaps)

        if self._timing.one_swap and step.last and not job.no_overnight_swaps:
            return self.hours_on_bed(step)

        return hours

    def earliest_start(self, step: Step, job: Job) -> int | None:
        """The first moment this run could start after the step, with its spools in the slots."""
        removal: Block | None = None
        ready = step.finish

        if step.last and self._timing.one_swap:
            ready += self._timing.cooling
        elif step.last:
            removal = self.hours_on_bed(step).fit(
                step.finish + self._timing.cooling, self._timing.handling
            )

            if removal is None:
                return None

            ready = removal.end

        reviewed = self.reviews_after(step, removal)
        start = self._calendar.first_start(
            self.hours_to_start(step, job),
            ready=ready,
            lead=self.swap_before(step),
            duration=job.duration,
            not_before=max(job.release, *self.review_ends(job, reviewed), 0),
            awake=job.no_overnight_running,
        )

        if start is None or job.pinned_start is None:
            return start

        return max(start, job.pinned_start)

    def removals(self, step: Step) -> Iterator[tuple[Block | None, int, int, int]]:
        """Ways to take the last print off: (block, seconds late, window, visits so far).

        As early as possible is best for everything but the number of visits. To save one, the
        print can wait on the bed until the window in which the next one starts. When taking off is
        part of the swap before the next start, there is no block yet: see ``part_of_the_swap``.
        """
        if not step.last or self._timing.one_swap:
            yield None, step.late, step.window, step.visits
            return

        hours = self.hours_on_bed(step)
        ready = step.finish + self._timing.cooling
        first = hours.fit(ready, self._timing.handling)

        if first is None:
            return

        blocks = [first]

        if self._aim is not Aim.FASTEST and first.window != step.window:
            blocks += self._later_removals(step, hours, ready, first.window)

        for block in blocks:
            late = self.late_after(step, block.end)

            if late is not None:
                yield block, late, block.window, step.visits + (block.window != step.window)

    def part_of_the_swap(
        self, step: Step, start: int, lead: int, window: int
    ) -> tuple[Block, int] | None:
        """Taking the last print off at the beginning of the swap, and the seconds late with it.
        None when that is too late for a hard deadline."""
        begin = start - lead
        block = Block(begin, begin + self._timing.handling, window)
        late = self.late_after(step, block.end)

        return None if late is None else (block, late)

    def _later_removals(
        self, step: Step, hours: AttendedHours, ready: int, after: int
    ) -> Iterator[Block]:
        limit = self._calendar.horizon_end

        if self._limits is not None:
            # This removal, then every print that is left with the removals and cooling in between.
            limit = self._limits.finish - step.work_left + self._timing.cooling

        for window in range(after + 1, len(self._calendar.windows)):
            if self._calendar.windows[window].begin > limit:
                return

            block = hours.fit_in_window(window, ready, self._timing.handling)

            if block is not None:
                yield block

    def starts(
        self,
        step: Step,
        job: Job,
        ready: int,
        not_before: int,
        lead: int,
        *,
        before: int | None = None,
        every_window: bool = False,
    ) -> Iterator[tuple[int, int, int]]:
        """Useful starts: (instant, operator window, 1 for a night finish)."""
        hours = self.hours_to_start(step, job)
        latest = self._latest_start(step, job)
        every_window = every_window or self._aim is not Aim.FASTEST

        if before is not None:
            latest = min(latest, before - 1)

        # Most runs can use exactly the same swap after this print.
        if (
            not every_window
            and not self._timing.prefer_daytime_finish
            and not job.no_overnight_running
            and job.pinned_start is None
            and not_before <= ready
        ):
            block = hours.fit(ready, lead)
            if block is not None and block.end <= latest:
                yield block.end, block.window, 0
            return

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

            # A later window is only of use for its own visit, or to avoid the first night finish.
            if every_window or not found_any or not night:
                found_any = True
                yield start, segment.window, night

            if night:
                by_day = self._settle(job, start, until, daytime=True)

                if by_day is None:
                    continue

                yield by_day, segment.window, 0

            if not every_window:
                return

    def _latest_start(self, step: Step, job: Job) -> int:
        latest = self._calendar.horizon_end

        if self._limits is not None:
            # Everything left has to fit before the limit. Nothing is removed after the last print.
            work = step.work_left - self.between
            latest = min(latest, self._limits.finish - work)

        if job.pinned_start is not None:
            latest = min(latest, job.pinned_start)

        return latest

    def _settle(self, job: Job, earliest: int, latest: int, *, daytime: bool) -> int | None:
        """The first instant from ``earliest`` that respects the pin and the nights."""
        start = earliest if job.pinned_start is None else max(earliest, job.pinned_start)

        return self._calendar.settle(
            start, latest, job.duration, awake=job.no_overnight_running, by_day=daytime
        )

    def _is_night_finish(self, finish: int) -> int:
        if not self._timing.prefer_daytime_finish:
            return 0

        return int(self._calendar.sleep_at(finish) is not None)

    # --- Reviews, deadlines and spools -----------------------------------------------------------

    def reviews_after(self, step: Step, removal: Block | None) -> tuple[int, ...]:
        if removal is None or not self._timing.reviews:
            return step.reviewed

        ends = list(step.reviewed)
        on_bed = self._bit_on_bed(step)

        for index, review in enumerate(self._timing.reviews):
            if on_bed & review.tests and not review.tests & ~step.done:
                block = self._calendar.attended.fit(removal.end, review.length)
                ends[index] = block.end if block else self._calendar.horizon_end + 1

        return tuple(ends)

    def review_ends(self, job: Job, reviewed: tuple[int, ...]) -> Iterator[int]:
        yield 0

        for index, review in enumerate(self._timing.reviews):
            if review.dependents & job.bit:
                yield reviewed[index]

    def late_after(self, step: Step, removed_at: int) -> int | None:
        """Seconds late so far, or None when a hard deadline is missed."""
        late = step.late
        on_bed = self._bit_on_bed(step)

        for due in self._timing.dues:
            ended_at = step.finish if due.at_finish else removed_at

            if not on_bed & due.jobs or due.jobs & ~step.done or ended_at <= due.at:
                continue

            if due.hard:
                return None

            late += ended_at - due.at

        return late

    def misses_hard_deadline(self, finish: int, done: int) -> bool:
        for due in self._timing.dues:
            if not due.hard:
                continue

            left = [job for job in self._timing.jobs if job.bit & due.jobs & ~done]

            if left and finish + self._timing.handling + sum(j.duration for j in left) > due.at:
                return True

        return False

    def loadings(self, step: Step, job: Job) -> Iterator[tuple[frozenset[int], int]]:
        """Spools that stay loaded for later runs, and how many had to be loaded for this one."""
        if not self._timing.track_spools:
            yield step.loaded, 0
            return

        loads = len(job.spools - step.loaded)
        needed = self.needed_after(step.done | job.bit)
        others = sorted((step.loaded - job.spools) & needed)
        room = self._timing.slot_count - len(job.spools)
        stays = job.spools & needed

        if len(others) <= room:
            yield stays | frozenset(others), loads
            return

        for kept in combinations(others, max(room, 0)):
            yield stays | frozenset(kept), loads

    def needed_after(self, done: int) -> frozenset[int]:
        known = self._still_needed.get(done)

        if known is None:
            known = frozenset(spool for spool, jobs in self._spool_users.items() if jobs & ~done)
            self._still_needed[done] = known

        return known

    def _bit_on_bed(self, step: Step) -> int:
        if step.job is not None:
            return step.job.bit

        return self._timing.on_bed.bit if self._timing.on_bed else 0

    def hours_on_bed(self, step: Step) -> AttendedHours:
        if step.job is not None:
            quiet = step.job.no_overnight_swaps
        else:
            quiet = self._timing.on_bed is not None and self._timing.on_bed.no_overnight_swaps

        return self._calendar.attended_hours(no_overnight_swaps=quiet)

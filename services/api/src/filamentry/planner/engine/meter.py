"""Bounds the work. Steps are counted, so the same input always stops at the same point."""

from collections.abc import Callable

type MonotonicClock = Callable[[], float]

_STEPS_BETWEEN_CLOCK_READS = 2_000


class Meter:
    """Counts steps against a limit, and optionally watches a clock the caller passed in."""

    def __init__(
        self,
        max_steps: int,
        *,
        clock: MonotonicClock | None = None,
        stop_at: float | None = None,
    ) -> None:
        self.max_steps = max_steps
        self.steps = 0
        self._clock = clock
        self._stop_at = stop_at
        self._read_clock_at = 0
        self._late = False

    @property
    def remaining(self) -> int:
        return 0 if self.exhausted else self.max_steps - self.steps

    @property
    def exhausted(self) -> bool:
        return self.steps >= self.max_steps or self._out_of_time()

    def spend(self, steps: int = 1) -> bool:
        """Count the steps; False once nothing is left."""
        self.steps += steps

        return not self.exhausted

    def part(self, steps: int) -> Meter:
        """A smaller budget with the same clock, for one part of the work."""
        return Meter(steps, clock=self._clock, stop_at=self._stop_at)

    def _out_of_time(self) -> bool:
        if self._late or self._clock is None or self._stop_at is None:
            return self._late

        if self.steps >= self._read_clock_at:
            self._read_clock_at = self.steps + _STEPS_BETWEEN_CLOCK_READS
            self._late = self._clock() >= self._stop_at

        return self._late

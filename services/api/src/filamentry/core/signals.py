"""How the app says where a value came from and how far it can be trusted."""

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict

from filamentry.core.quantities import UtcInstant

CLOCK_TOLERANCE_S = 5


class Provenance(StrEnum):
    """Origin of a quantity or fact. Kept beside the value, never merged into it."""

    MEASURED = "measured"
    MANUAL = "manual"
    SLICER = "slicer"
    HISTORICAL = "historical"
    PREDICTED = "predicted"
    OBSERVED = "observed"
    SIMULATED = "simulated"


class SignalState(StrEnum):
    """Why a live value is, or is not, shown. Only ``fresh`` may look live."""

    FRESH = "fresh"
    STALE = "stale"
    UNKNOWN = "unknown"
    UNAVAILABLE = "unavailable"
    UNSUPPORTED = "unsupported"
    PERMISSION_DENIED = "permission_denied"


class Reading[T](BaseModel):
    """One live signal. A stale reading keeps its last value and the time it was observed.

    ``observed_at`` is the server's receipt time, never a device clock.
    """

    model_config = ConfigDict(frozen=True)

    state: SignalState
    value: T | None = None
    observed_at: UtcInstant | None = None
    provenance: Provenance | None = None

    def aged(self, now: datetime, fresh_for_s: int) -> Reading[T]:
        """The same reading, marked stale once it is older than ``fresh_for_s``."""
        if self.state is not SignalState.FRESH:
            return self

        # Without a time nobody can say that it is still true.
        if self.observed_at is None:
            return self.model_copy(update={"state": SignalState.UNKNOWN, "value": None})

        age_s = (now - self.observed_at).total_seconds()

        # A time in the future is a clock problem, not a sign of freshness.
        if -CLOCK_TOLERANCE_S <= age_s <= fresh_for_s:
            return self

        return self.model_copy(update={"state": SignalState.STALE})

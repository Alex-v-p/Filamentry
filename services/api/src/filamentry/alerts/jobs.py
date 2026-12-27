"""Background work of the alerts module."""

from filamentry.alerts import pictures
from filamentry.core.jobs import JobRegistry, LoopTask

HOUSEKEEPING_INTERVAL_S = 300


def register(registry: JobRegistry) -> None:
    registry.loop(LoopTask("alerts.cleanup", HOUSEKEEPING_INTERVAL_S, pictures.remove_old_ones))

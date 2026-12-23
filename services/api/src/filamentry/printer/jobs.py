"""Background work of the printer module."""

from filamentry.core.jobs import JobRegistry, LoopTask
from filamentry.printer.config import get_printer_settings
from filamentry.printer.observer import Observation


def register(registry: JobRegistry) -> None:
    """Observation is a loop, not a job: only the newest look matters."""
    observation = Observation()
    registry.loop(
        LoopTask(
            name="printer-observe",
            interval_s=get_printer_settings().poll_s,
            run=observation.run,
        )
    )

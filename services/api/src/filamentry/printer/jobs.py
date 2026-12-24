"""Background work of the printer module."""

import atexit

from filamentry.core.jobs import JobRegistry, LoopTask
from filamentry.printer.config import get_printer_settings
from filamentry.printer.filament_use import report_every_minute
from filamentry.printer.observer import Observation


def register(registry: JobRegistry) -> None:
    """Observation is a loop, not a job: only the newest look matters."""
    observation = Observation()
    # A loop hears nothing when the worker stops. This runs after its last round, and frees the
    # printer's few connection slots at once instead of after the printer's own timeout.
    atexit.register(observation.close)
    registry.loop(
        LoopTask(
            name="printer-observe",
            interval_s=get_printer_settings().poll_s,
            run=observation.run,
        )
    )
    # An estimate can become old while a print waits, and nothing else would tell its spool.
    registry.loop(LoopTask(name="printer-filament-use", interval_s=60, run=report_every_minute))

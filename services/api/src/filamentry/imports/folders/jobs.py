"""Background work of the watched folders."""

from filamentry.core.jobs import JobRegistry, LoopTask
from filamentry.imports.folders import service

CHECK_INTERVAL_S = 30
# A check copies every new file, which takes a while for a large folder.
CHECK_MAX_RUN_S = 3600


def register(registry: JobRegistry) -> None:
    registry.loop(
        LoopTask(
            "imports.folder_checks",
            CHECK_INTERVAL_S,
            service.check_due_folders,
            max_run_s=CHECK_MAX_RUN_S,
        )
    )

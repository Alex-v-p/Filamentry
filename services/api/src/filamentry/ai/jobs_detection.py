"""Background work for camera detection."""

from filamentry.ai import detection, detection_schedule, retention
from filamentry.core.jobs import JobRegistry, Lane, LoopTask

LOOK_INTERVAL_S = 5
HOUSEKEEPING_INTERVAL_S = 300


def register(registry: JobRegistry) -> None:
    registry.handler(detection.JOB_KIND, detection.execute, Lane.DETECTION)
    registry.loop(LoopTask("ai.detection", LOOK_INTERVAL_S, detection_schedule.schedule_looks))
    registry.loop(LoopTask("ai.cleanup", HOUSEKEEPING_INTERVAL_S, retention.remove_old_frames))

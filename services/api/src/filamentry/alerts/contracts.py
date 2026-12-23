"""How other modules report something the owner should see."""

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID


class AlertCategory(StrEnum):
    VISUAL_FAILURE = "visual_failure"  # a possible problem seen by the camera; needs a look
    PRINTER_FAILURE = "printer_failure"  # reported by the printer itself
    NEEDS_ATTENTION = "needs_attention"  # paused or waiting for the owner
    CAMERA_INTERRUPTED = "camera_interrupted"
    TELEMETRY_INTERRUPTED = "telemetry_interrupted"
    TEMPERATURE = "temperature"
    FINISH_SHIFTED = "finish_shifted"
    LOW_STOCK = "low_stock"
    PRINT_FINISHED = "print_finished"


class Severity(StrEnum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


@dataclass(frozen=True)
class AlertSignal:
    """One finding. ``finding_key`` deduplicates; ``incident_key`` groups findings.

    Reporting a finding twice changes nothing. Several findings with one incident key make one
    incident and at most one notification. After ``resolve`` the same incident key can open a new
    incident, so keys name the problem ("camera:<printer id>"), not the occurrence.
    """

    finding_key: str
    incident_key: str
    category: AlertCategory
    severity: Severity
    title: str
    detail: str
    observed_at: datetime
    printer_id: UUID | None = None
    attempt_id: UUID | None = None
    evidence: dict[str, Any] = field(default_factory=dict)
    simulated: bool = False


@dataclass(frozen=True)
class ReportedAlert:
    incident_id: UUID
    new_finding: bool
    new_incident: bool

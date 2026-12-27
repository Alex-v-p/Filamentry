"""What the page Camera detection shows, and the coverage of one print for every page."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.ai import (
    detection_print,
    detection_rules,
    detection_settings,
    detection_status,
    frames,
    service,
)
from filamentry.ai.contracts import DetectionSource
from filamentry.ai.detection_status import CheckedCoverage
from filamentry.ai.models import DetectionSample
from filamentry.ai.schemas_detection import (
    CheckedPrint,
    CoverageStretch,
    DetectionModel,
    DetectionPage,
    DetectionSettingsOut,
    DetectionSwitchOut,
    KeptPictures,
    MissedLooks,
    PrintAlert,
    PrintCoverageOut,
)
from filamentry.core.errors import NotFoundError
from filamentry.printer import service as printer
from filamentry.printer.contracts import SourceKind

_EARLIER_PRINTS = 3
# The choices for "Keep recent pictures": 10 min, 30 min and 2 h.
_KEEP_CHOICES_S = (600, 1800, 7200)

_SOURCES = {SourceKind.DEMO: DetectionSource.DEMO, SourceKind.OWN: DetectionSource.OWN}


def page(session: Session) -> DetectionPage:
    followed = printer.source_state(session)
    source = None if followed.printer_id is None else _SOURCES.get(followed.kind)
    recent = _recent_pictures(session)

    return DetectionPage(
        source=source,
        settings=DetectionSettingsOut.model_validate(detection_settings.settings(session)),
        switches=[
            switch_out(session, detection_settings.switch(session, one)) for one in DetectionSource
        ],
        this_print=_this_print(session, source),
        earlier_prints=_earlier_prints(session, source),
        model=_model(session),
        # Its figures come from the trial's own module (slice trials-api).
        trial=None,
        recent_pictures=recent,
        expected_sizes=_expected_sizes(recent),
    )


def switch_out(session: Session, one: detection_settings.Switch) -> DetectionSwitchOut:
    return DetectionSwitchOut(
        source=one.source,
        is_on=one.is_on,
        changed_at=one.changed_at,
        blocked_by=detection_settings.blocked_by(session, one.source),
        version=one.version,
    )


# ── Prints ──────────────────────────────────────────────────────────────────────────────────────
def coverage_of(session: Session, attempt_id: UUID) -> PrintCoverageOut:
    found = detection_status.print_coverage(session, attempt_id)

    if found is None:
        raise NotFoundError("Nothing is known about pictures of this print.")

    return _coverage_out(attempt_id, found)


def _coverage_out(attempt_id: UUID, found: CheckedCoverage) -> PrintCoverageOut:
    result = found.coverage

    return PrintCoverageOut(
        attempt_id=attempt_id,
        stretches=[CoverageStretch.model_validate(one) for one in result.stretches],
        checked=result.checked,
        expected=result.expected,
        percent=result.percent,
        missed=[MissedLooks(reason=reason, count=count) for reason, count in result.missed],
        claim=result.claim,
        paused_s=result.paused_s,
        pauses=result.pauses,
        counted_until=result.counted_until,
        start_known=result.start_known,
        end_known=result.end_known,
        last_checked_at=result.last_checked_at,
        nothing_seen=result.nothing_seen,
        reached_without_alert=result.reached_without_alert,
        is_demo=result.is_demo,
    )


def _this_print(session: Session, source: DetectionSource | None) -> CheckedPrint | None:
    for attempt in printer.active_attempts(session):
        if detection_print.source_of(simulated=attempt.simulated) is source:
            return _checked_print(session, attempt.attempt_id)

    return None


def _earlier_prints(session: Session, source: DetectionSource | None) -> list[CheckedPrint]:
    if source is None:
        return []

    ended = detection_print.ended_prints(
        session, is_demo=source is DetectionSource.DEMO, limit=_EARLIER_PRINTS
    )
    shown = [_checked_print(session, attempt_id) for attempt_id in ended]

    return [one for one in shown if one is not None]


def _checked_print(session: Session, attempt_id: UUID) -> CheckedPrint | None:
    found = detection_status.print_coverage(session, attempt_id)

    if found is None:
        return None

    return CheckedPrint(
        attempt_id=attempt_id,
        name=found.facts.name or "",
        started_at=found.facts.started_at,
        is_demo=found.facts.is_demo,
        coverage=_coverage_out(attempt_id, found) if found.was_ever_on else None,
        alerts=[PrintAlert(alert_id=one.alert_id, problem=one.kind) for one in found.problems],
    )


# ── The model ───────────────────────────────────────────────────────────────────────────────────
def _model(session: Session) -> DetectionModel:
    """About the owner's own prints, also while the recorded demo is followed."""
    status = service.status(session)
    trial = detection_settings.finished_trial(session)
    switch = detection_settings.switch(session, DetectionSource.OWN)
    # The trial it was turned on with can be deleted by now.
    tried = trial.model_name if trial is not None else switch.trial_model

    return DetectionModel(
        name=status.vision_model,
        node_name=status.name,
        state=status.state,
        not_checking_since=_not_checking_since(session),
        changed_since_trial=(
            tried is not None and status.vision_model is not None and tried != status.vision_model
        ),
    )


def _not_checking_since(session: Session) -> datetime | None:
    for attempt in printer.active_attempts(session):
        if not attempt.simulated:
            return detection_status.not_checking_since(session, attempt.attempt_id)

    return None


# ── Recent pictures ─────────────────────────────────────────────────────────────────────────────
def _recent_pictures(session: Session) -> KeptPictures:
    paths = session.scalars(
        select(DetectionSample.evidence_path).where(DetectionSample.evidence_path.is_not(None))
    )
    sizes = []

    for path in paths:
        if path is None:
            continue

        try:
            sizes.append(frames.path_of(path).stat().st_size)
        except OSError:
            # The cache was cleared, for example.
            continue

    return KeptPictures(count=len(sizes), size_bytes=sum(sizes) if sizes else None)


def _expected_sizes(recent: KeptPictures) -> dict[int, int]:
    """The average picture times how many there are after so long. Nothing to go by: empty."""
    if recent.size_bytes is None:
        return {}

    average = recent.size_bytes / recent.count

    return {
        seconds: round(average * (seconds // detection_rules.LOOK_INTERVAL_S))
        for seconds in _KEEP_CHOICES_S
    }

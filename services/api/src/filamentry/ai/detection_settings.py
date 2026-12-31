"""How the detector looks, and for which source it is on.

The recorded demo and an own printer each have their own switch. The recording's is on from the
moment its data is loaded: its findings come with it, so it needs no AI and no trial. An own printer
starts with it off, and only a finished trial of the owner's model lets it be turned on.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.activity.sentences import change
from filamentry.ai import detection_history, detection_print, detection_state, service
from filamentry.ai.contracts import (
    DetectionSource,
    Feature,
    ProviderKind,
    Sensitivity,
    TrialRunState,
)
from filamentry.ai.models import (
    DetectionSample,
    DetectionSettings,
    DetectionSwitch,
    Trial,
    TrialRun,
)
from filamentry.ai.schemas_detection import (
    DetectionBlock,
    DetectionSettingsUpdate,
    DetectionSwitchUpdate,
)
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError
from filamentry.printer import service as printer
from filamentry.printer.contracts import SourceKind, SourceState

_SINGLE_ROW = 1

# D7: Medium, two pictures in a row, 30 min.
_START_VALUES: dict[str, Any] = {
    "sensitivity": Sensitivity.NORMAL,
    "persistence_s": 30,
    "keep_recent_s": 30 * 60,
}

_BLOCKED = {
    DetectionBlock.NO_PRINTER: "There is no own printer to watch.",
    DetectionBlock.NO_CAMERA: "This printer has no camera.",
    DetectionBlock.AI_OFF: "AI is off.",
    DetectionBlock.NOT_SET_UP: "No AI is set up that can look at your own prints.",
    DetectionBlock.NO_PICTURE_MODEL: "No model that reads pictures is set up.",
    DetectionBlock.TEST_FAILED: (
        "The model couldn't read the picture of the last connection test. Test it again."
    ),
    DetectionBlock.TRIAL_NEEDED: "Finish a trial with your own model first.",
}


# ── The settings ────────────────────────────────────────────────────────────────────────────────
def settings(session: Session, *, lock: bool = False) -> DetectionSettings:
    now = utc_now()
    session.execute(
        insert(DetectionSettings)
        .values(id=_SINGLE_ROW, version=1, created_at=now, updated_at=now, **_START_VALUES)
        .on_conflict_do_nothing()
    )

    return session.get_one(DetectionSettings, _SINGLE_ROW, with_for_update=lock or None)


def rule_now(session: Session) -> tuple[str, int]:
    """Sensitivity and duration, without making the row: loading the demo data leaves nothing of its
    own behind."""
    row = session.get(DetectionSettings, _SINGLE_ROW)

    if row is None:
        return _START_VALUES["sensitivity"], _START_VALUES["persistence_s"]

    return row.sensitivity, row.persistence_s


def update_settings(
    session: Session, actor: Actor, wanted: DetectionSettingsUpdate
) -> DetectionSettings:
    """They count from the next picture on; what was found before stays."""
    row = settings(session, lock=True)
    changes = _differences(row, wanted.model_dump(exclude={"version"}))

    # Sending the current values again is a repeat, also with an older version number.
    if not changes:
        return row

    row.check_version(wanted.version)
    pictures_go = "keep_recent_s" in changes and has_pictures_older_than(
        session, wanted.keep_recent_s
    )
    apply_settings(row, changes)
    session.flush()
    detection_history.settings_changed(session, actor, changes, pictures_go=pictures_go)

    return row


def has_pictures_older_than(session: Session, seconds: int) -> bool:
    """Whether recent pictures go now that would have stayed with a longer time."""
    older = select(DetectionSample.id).where(
        DetectionSample.evidence_path.is_not(None),
        DetectionSample.created_at < utc_now() - timedelta(seconds=seconds),
    )

    return session.scalars(older.limit(1)).first() is not None


def _differences(row: DetectionSettings, wanted: dict[str, Any]) -> dict[str, Any]:
    return {
        name: change(getattr(row, name), value)
        for name, value in wanted.items()
        if getattr(row, name) != value
    }


def apply_settings(row: DetectionSettings, changes: dict[str, Any]) -> None:
    for name, one in changes.items():
        setattr(row, name, one["to"])


# ── The switches ────────────────────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class Switch:
    source: DetectionSource
    is_on: bool
    changed_at: datetime | None  # None: never touched
    trial_model: str | None
    version: int


def followed_source(followed: SourceState) -> DetectionSource | None:
    if followed.printer_id is None:
        return None

    return {
        SourceKind.DEMO: DetectionSource.DEMO,
        SourceKind.OWN: DetectionSource.OWN,
    }.get(followed.kind)


def _start_of(source: DetectionSource) -> Switch:
    return Switch(source, source is DetectionSource.DEMO, None, None, version=0)


def switch(session: Session, source: DetectionSource) -> Switch:
    row = session.get(DetectionSwitch, source)

    if row is None:
        return _start_of(source)

    return Switch(source, row.is_on, row.changed_at, row.trial_model, row.version)


def update_switch(session: Session, actor: Actor, wanted: DetectionSwitchUpdate) -> Switch:
    """With a sensitivity both are saved in one step: "Turn on with Medium"."""
    row = settings(session, lock=True)
    before = switch(session, wanted.source)
    changes: dict[str, Any] = {}

    if before.is_on != wanted.is_on:
        changes["is_on"] = change(before.is_on, wanted.is_on)

    if wanted.sensitivity is not None:
        changes |= _differences(row, {"sensitivity": wanted.sensitivity})

    if not changes:
        return before

    if wanted.version != before.version:
        raise_changed_elsewhere(before.version)

    if "is_on" in changes:
        set_switch(session, wanted.source, is_on=wanted.is_on)

    apply_settings(row, {name: one for name, one in changes.items() if name != "is_on"})
    session.flush()
    detection_history.settings_changed(session, actor, changes, source=wanted.source)

    return switch(session, wanted.source)


def raise_changed_elsewhere(current_version: int) -> None:
    raise ConflictError(
        "This was changed on another device in the meantime. Reload and try again.",
        code="changed_elsewhere",
        context={"current_version": current_version},
    )


def set_switch(session: Session, source: DetectionSource, *, is_on: bool) -> None:
    """Every way to turn it on goes through here, also an undo. The caller holds ``settings``."""
    trial = None

    if is_on:
        require_can_turn_on(session, source)

    if is_on and source is DetectionSource.OWN:
        trial = finished_trial(session)

    now = utc_now()
    row = session.get(DetectionSwitch, source)

    if row is None:
        row = DetectionSwitch(source=source, is_on=is_on, changed_at=now)
        session.add(row)

    row.is_on = is_on
    row.changed_at = now

    if trial is not None:
        row.trial_id = trial.trial_id
        row.trial_model = trial.model_name

    session.flush()
    # At once, so that the bar of a running print has the moment of the switch.
    detection_state.note_running_prints(session, source)


def require_can_turn_on(session: Session, source: DetectionSource) -> None:
    block = blocked_by(session, source)

    if block is not None:
        raise ConflictError(_BLOCKED[block], code=block)


@dataclass(frozen=True)
class FinishedTrial:
    trial_id: UUID
    model_name: str | None


def finished_trial(session: Session) -> FinishedTrial | None:
    """The newest one that the owner's own model finished, with own or sample pictures.

    The example of the demo data and the sample AI say nothing about that model, and a trial that
    was deleted isn't there any more.
    """
    found = session.execute(
        select(Trial.id, TrialRun.model_version)
        .join(TrialRun, TrialRun.trial_id == Trial.id)
        .where(
            TrialRun.state == TrialRunState.FINISHED,
            TrialRun.sample.is_(False),
            Trial.is_example.is_(False),
        )
        .order_by(TrialRun.finished_at.desc().nulls_last(), TrialRun.id.desc())
        .limit(1)
    ).first()

    return None if found is None else FinishedTrial(*found)


def blocked_by(session: Session, source: DetectionSource) -> DetectionBlock | None:
    """Why it can't be turned on, or can't check while it is on."""
    if source is DetectionSource.DEMO:
        return None

    followed = printer.source_state(session)

    if followed.kind is not SourceKind.OWN or followed.printer_id is None:
        return DetectionBlock.NO_PRINTER

    if not detection_print.has_camera(printer.get_printer(session, followed.printer_id)):
        return DetectionBlock.NO_CAMERA

    if not service.controls(session).enabled:
        return DetectionBlock.AI_OFF

    status = service.status(session)

    if status.provider_kind != ProviderKind.OPENAI_COMPATIBLE:
        return DetectionBlock.NOT_SET_UP

    if status.vision_model is None:
        return DetectionBlock.NO_PICTURE_MODEL

    if service.failed_step(session, Feature.DETECTION):
        return DetectionBlock.TEST_FAILED

    # Once on, it goes on after its trial was deleted.
    if not switch(session, source).is_on and finished_trial(session) is None:
        return DetectionBlock.TRIAL_NEEDED

    return None

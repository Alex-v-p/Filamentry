"""The AI switches, limits and health. Other parts of this module build on these.

Whether a request may leave at all is decided here: ``provider_for`` for the features, and
``check_health`` and ``node_to_test`` for the node itself. With "Use AI" off none of them gives a
provider.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import case, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import ActivityEvent, Actor
from filamentry.ai import history, history_text, sample_scope
from filamentry.ai.contracts import (
    AiState,
    Feature,
    ProviderKind,
    RunStatus,
    SampleStatus,
    Sensitivity,
)
from filamentry.ai.demo_removal import count_demo, remove_demo
from filamentry.ai.models import Controls, DetectionSample, Health, Run
from filamentry.ai.providers import get_provider, is_node_set_up
from filamentry.ai.providers.base import (
    AiError,
    AiProvider,
    ChatRequest,
    NotConfigured,
    TimedOut,
    Unreachable,
)
from filamentry.ai.providers.sample import SampleProvider
from filamentry.ai.replies import ConnectionTestReply, ask_model
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.errors import ConflictError, ServiceUnavailableError
from filamentry.core.jobs import Lane
from filamentry.core.settings import get_settings

__all__ = ["count_demo", "remove_demo"]

SINGLE_ROW = 1

DEFAULT_CONTROLS: dict[str, Any] = {
    "enabled": True,
    "ask_enabled": True,
    "tags_enabled": True,
    "summaries_enabled": False,
    # The owner switches the camera detector on himself.
    "detection_enabled": False,
    "auto_generate": False,
    "auto_accept_tags": False,
    "queue_limit": 50,
    "run_timeout_s": 60,
    "background_expiry_s": 24 * 3600,
    "detection_sensitivity": Sensitivity.NORMAL,
    "detection_persistence_s": 30,
    "meaning_on": True,
    # Only the owner turns it on, and only beside demo data.
    "sample_ai_on": False,
}

# The switch of each feature. By the text of ``Run.feature``, which also has "meaning".
SWITCHES = {
    "ask": "ask_enabled",
    "tags": "tags_enabled",
    "summaries": "summaries_enabled",
    "detection": "detection_enabled",
    "meaning": "meaning_on",
}

# The step of the connection test that a feature can't do without. Suggested tags go on with names
# and notes when the model for pictures fails.
NEEDED_STEP = {
    "ask": "text",
    "summaries": "text",
    "detection": "pictures",
    "meaning": "meaning",
}

_NO_ANSWER = (TimedOut.code, Unreachable.code)


def controls(session: Session, *, lock: bool = False) -> Controls:
    """Whoever locks this row and runs takes this row first (``runs.save_settings``)."""
    row = session.get(Controls, SINGLE_ROW, with_for_update=lock)

    # Only without a row: an insert waits for whoever is saving the row that is there.
    if row is not None:
        return row

    session.execute(
        insert(Controls)
        .values(
            id=SINGLE_ROW,
            version=1,
            created_at=utc_now(),
            updated_at=utc_now(),
            **DEFAULT_CONTROLS,
        )
        .on_conflict_do_nothing()
    )

    return session.get_one(Controls, SINGLE_ROW, with_for_update=lock)


@dataclass(frozen=True)
class SavedControls:
    row: Controls
    # name -> its old and new value. Empty: nothing changed, and there is no entry either.
    changes: dict[str, dict[str, Any]]
    event_id: UUID | None
    cancelled: tuple[UUID, ...] = ()


def change_controls(
    session: Session, actor: Actor, version_read: int, values: dict[str, Any]
) -> Controls:
    """Only the values. ``runs.save_settings`` also cancels the work that a switch stops."""
    return save_controls(session, actor, version_read, values).row


def save_controls(
    session: Session,
    actor: Actor,
    version_read: int,
    values: dict[str, Any],
    *,
    cancel_affected: Callable[[set[str]], list[UUID]] | None = None,
) -> SavedControls:
    row = controls(session, lock=True)
    changes = {
        name: {"from": getattr(row, name), "to": value}
        for name, value in values.items()
        if getattr(row, name) != value
    }

    # Sending the current values again is a repeat, also with an older version number.
    if not changes:
        return SavedControls(row, {}, None)

    row.check_version(version_read)

    if changes.get("sample_ai_on", {}).get("to") and not sample_scope.exists(session):
        raise ConflictError(
            "The sample AI is only there with demo data and without an AI node.",
            code="no_sample_ai",
        )

    for name, change in changes.items():
        setattr(row, name, change["to"])

    session.flush()
    turned_off = {name for name, change in changes.items() if change["to"] is False}
    cancelled = cancel_affected(turned_off) if cancel_affected else []
    words = history_text.settings_changed(changes)
    changed_values = [history.setting_value(name) for name in changes]
    event_id = activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="ai.controls_changed",
            target_type="ai_controls",
            target_id=None,
            sentence=words.sentence,
            detail=words.detail,
            changes=changes,
            facts={"cancelled_run_ids": [str(run_id) for run_id in cancelled]} if cancelled else {},
            undo=history.while_unchanged(changed_values),
            ends_undo=history.changed(changed_values),
        ),
    )

    return SavedControls(row, changes, event_id, tuple(cancelled))


def feature_is_on(row: Controls, feature: str) -> bool:
    return row.enabled and bool(getattr(row, SWITCHES[feature]))


# ── Which provider answers ──────────────────────────────────────────────────────────────────────
def uses_node(session: Session) -> bool:
    """Whether requests go to the owner's node at present."""
    return controls(session).enabled and is_node_set_up()


def provider_for(session: Session, feature: Feature) -> AiProvider:
    """The provider, or a ``ServiceUnavailableError`` that says why AI cannot be used."""
    row = controls(session)

    if not feature_is_on(row, feature):
        raise _switched_off("This AI feature is switched off.")

    if failed_step(session, feature):
        raise ServiceUnavailableError(
            "The last connection test failed for this. Test the connection again.",
            code="ai_test_failed",
        )

    provider = _provider(session, row)

    # Prints and pictures: it recognises nothing, and the findings of the recording are its own.
    if feature is Feature.DETECTION and sample_scope.is_limited(provider):
        raise _sample_only()

    return provider


def provider_for_trial(session: Session) -> AiProvider:
    """A trial only needs AI as a whole: it is how the owner judges the detector before use."""
    row = controls(session)

    if not row.enabled:
        raise _switched_off("AI is switched off.")

    provider = _provider(session, row)

    if sample_scope.is_limited(provider):
        raise _sample_only()

    return provider


def _switched_off(detail: str) -> ServiceUnavailableError:
    return ServiceUnavailableError(detail, code="ai_switched_off")


def _sample_only() -> ServiceUnavailableError:
    return ServiceUnavailableError(
        "The sample AI can't check your own pictures.", code=sample_scope.SAMPLE_ONLY
    )


def _provider(session: Session, row: Controls) -> AiProvider:
    """The node, or the sample AI where there is none. Never one after the other failed."""
    if sample_scope.is_on(session, row):
        return SampleProvider()

    try:
        return get_provider()
    except AiError as error:
        raise ServiceUnavailableError(error.detail, code=error.code) from error


def failed_step(session: Session, feature: str) -> bool:
    """Whether a connection test found that this can't work, and no later one that it can (D8,
    "State of the node"). A test is about the node; one that got no answer found nothing."""
    health = session.get(Health, SINGLE_ROW)
    needed = NEEDED_STEP.get(feature)

    if health is None or not health.test_steps or needed is None or not is_node_set_up():
        return False

    return needed in health.test_steps.get("failed", ())


# ── Health ──────────────────────────────────────────────────────────────────────────────────────
def store_health(
    session: Session,
    state: AiState,
    detail: str | None,
    capabilities: dict[str, Any] | None = None,
) -> None:
    now = utc_now()
    values: dict[str, Any] = {"state": state, "detail": detail, "checked_at": now}

    if capabilities is not None:
        values["capabilities"] = capabilities

    # "Doesn't answer since 18:24": the first check that found it so.
    since = case((Health.state == state, func.coalesce(Health.state_since, now)), else_=now)
    session.execute(
        insert(Health)
        .values(id=SINGLE_ROW, state_since=now, **values)
        .on_conflict_do_update(index_elements=[Health.id], set_={**values, "state_since": since})
    )
    # What this session read before is older.
    session.get(Health, SINGLE_ROW, populate_existing=True)


def store_test(session: Session, steps: list[dict[str, Any]], tested_at: datetime) -> None:
    """After ``store_health``: the row is there."""
    health = session.get_one(Health, SINGLE_ROW, with_for_update=True)
    failed = set((health.test_steps or {}).get("failed", ()))

    # A step that got no answer, or wasn't run, says nothing new about what the model can do: the
    # node may sleep, or still be loading the model.
    for step in steps:
        if step["outcome"] == "failed":
            if step.get("reason") not in _NO_ANSWER:
                failed.add(step["step"])
        elif step["outcome"] != "not_run":
            failed.discard(step["step"])

    health.test_steps = {"steps": steps, "failed": sorted(failed)}
    health.tested_at = tested_at
    session.flush()


def is_ready(session: Session) -> bool:
    """Whether the last health check found the AI ready."""
    health = session.get(Health, SINGLE_ROW)

    return health is not None and health.state == AiState.READY


def note_failure(session: Session, error: AiError) -> None:
    """A slow or unusable reply says nothing about whether the server is there."""
    if error.state is not AiState.UNKNOWN:
        store_health(session, error.state, error.detail)


def node_to_test(session: Session) -> AiProvider:
    """The owner's node, or why there is none to ask."""
    if not controls(session).enabled:
        raise _switched_off("AI is switched off.")

    try:
        return get_provider()
    except AiError as error:
        raise ServiceUnavailableError(error.detail, code=error.code) from error


def check_health(*, test_reply: bool = False) -> tuple[AiState, str | None, dict[str, Any] | None]:
    """Asks the node how it is, unless AI is off. Holds no transaction while waiting.

    With ``test_reply`` it also records whether the model manages a schema-checked JSON reply.
    """
    with unit_of_work() as session:
        row = controls(session)
        is_enabled, has_sample = row.enabled, sample_scope.is_on(session, row)

    if not is_enabled:
        return AiState.SWITCHED_OFF, "AI is switched off.", None

    if has_sample:
        return AiState.READY, None, None

    try:
        provider = get_provider()
    except NotConfigured as error:
        return AiState.SWITCHED_OFF, error.detail, None

    report = provider.health()
    capabilities = None

    if test_reply and report.state is AiState.READY:
        request = ChatRequest(
            task="connection_test",
            instructions="Set ok to true.",
            data={},
            reply_schema=ConnectionTestReply.model_json_schema(),
        )

        try:
            ask_model(provider, request, ConnectionTestReply, timeout_s=30)
            capabilities = {"json_reply": True}
        except AiError:
            capabilities = {"json_reply": False}

    return report.state, report.detail, capabilities


@dataclass(frozen=True)
class Status:
    name: str
    provider_kind: str
    text_model: str | None
    vision_model: str | None
    sample: bool
    state: AiState
    detail: str | None
    checked_at: datetime | None
    capabilities: dict[str, Any] | None
    queued: dict[str, int]
    last_run: Run | None
    last_error: Run | None


def _queued_per_lane(session: Session) -> dict[str, int]:
    """Waiting or running work. A lane without any is left at 0, which is known here."""
    per_feature = session.execute(
        select(Run.feature, func.count())
        .where(Run.status.in_([RunStatus.QUEUED, RunStatus.RUNNING]))
        .group_by(Run.feature)
    ).all()
    queued = {Lane.ASK: 0, Lane.BACKGROUND: 0, Lane.DETECTION: 0}

    for feature, count in per_feature:
        queued[Lane.ASK if feature == Feature.ASK else Lane.BACKGROUND] += count

    queued[Lane.DETECTION] = session.execute(
        select(func.count())
        .select_from(DetectionSample)
        .where(DetectionSample.status == SampleStatus.PENDING)
    ).scalar_one()

    return {str(lane): count for lane, count in queued.items()}


def status(session: Session) -> Status:
    settings = get_settings()
    row = controls(session)
    health = session.get(Health, SINGLE_ROW)
    state = AiState(health.state) if health else AiState.UNKNOWN
    is_real = (
        ProviderKind(settings.ai_provider) is ProviderKind.OPENAI_COMPATIBLE and is_node_set_up()
    )
    has_sample_ai = sample_scope.is_on(session, row)
    sample = has_sample_ai or (is_node_set_up() and not is_real)
    kind = ProviderKind.OFF

    if is_real:
        kind = ProviderKind.OPENAI_COMPATIBLE
    elif sample:
        kind = ProviderKind.FAKE

    if has_sample_ai:
        state = AiState.READY
    elif state is AiState.SWITCHED_OFF:
        # From before it was turned on again.
        state = AiState.UNKNOWN

    if kind is ProviderKind.OFF or not row.enabled:
        state = AiState.SWITCHED_OFF

    newest = select(Run).order_by(Run.created_at.desc(), Run.id.desc()).limit(1)

    return Status(
        name="Sample AI" if sample else settings.ai_display_name,
        provider_kind=kind,
        text_model=settings.ai_text_model if is_real else None,
        vision_model=settings.ai_vision_model if is_real else None,
        sample=sample,
        state=state,
        detail=health.detail if health else None,
        checked_at=health.checked_at if health else None,
        capabilities=health.capabilities if health else None,
        queued=_queued_per_lane(session),
        last_run=session.execute(newest).scalar_one_or_none(),
        last_error=session.execute(newest.where(Run.error.is_not(None))).scalar_one_or_none(),
    )

"""The AI switches, limits and health. Other parts of this module build on these."""

from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import ActivityEvent, Actor
from filamentry.ai import history, history_text
from filamentry.ai.contracts import (
    AiState,
    Feature,
    ProviderKind,
    RunStatus,
    SampleStatus,
    Sensitivity,
)
from filamentry.ai.models import Controls, DetectionSample, Health, Run
from filamentry.ai.providers import get_provider
from filamentry.ai.providers.base import AiError, AiProvider, ChatRequest
from filamentry.ai.replies import ConnectionTestReply, ask_model
from filamentry.core.clock import utc_now
from filamentry.core.errors import ServiceUnavailableError
from filamentry.core.jobs import Lane
from filamentry.core.settings import get_settings

SINGLE_ROW = 1

DEFAULT_CONTROLS: dict[str, Any] = {
    "enabled": True,
    "ask_enabled": True,
    "tags_enabled": True,
    "summaries_enabled": True,
    # The owner switches the camera detector on himself.
    "detection_enabled": False,
    "auto_generate": False,
    "auto_accept_tags": False,
    "queue_limit": 50,
    "run_timeout_s": 120,
    "background_expiry_s": 24 * 3600,
    "detection_sensitivity": Sensitivity.NORMAL,
    "detection_persistence_s": 30,
    "detection_interval_s": 30,
}


def controls(session: Session, *, lock: bool = False) -> Controls:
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


def change_controls(
    session: Session, actor: Actor, version_read: int, values: dict[str, Any]
) -> Controls:
    row = controls(session, lock=True)
    changes = {
        name: {"from": getattr(row, name), "to": value}
        for name, value in values.items()
        if getattr(row, name) != value
    }

    # Sending the current values again is a repeat, also with an older version number.
    if not changes:
        return row

    row.check_version(version_read)

    for name, change in changes.items():
        setattr(row, name, change["to"])

    session.flush()
    words = history_text.settings_changed(changes)
    changed_values = [history.setting_value(name) for name in changes]
    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="ai.controls_changed",
            target_type="ai_controls",
            target_id=None,
            sentence=words.sentence,
            detail=words.detail,
            changes=changes,
            undo=history.while_unchanged(changed_values),
            ends_undo=history.changed(changed_values),
        ),
    )

    return row


def feature_is_on(row: Controls, feature: Feature) -> bool:
    return row.enabled and bool(getattr(row, f"{feature}_enabled"))


def provider_for(session: Session, feature: Feature) -> AiProvider:
    """The provider, or a ``ServiceUnavailableError`` that says why AI cannot be used."""
    if not feature_is_on(controls(session), feature):
        raise _switched_off("This AI feature is switched off.")

    return _configured_provider()


def provider_for_trial(session: Session) -> AiProvider:
    """A trial only needs AI as a whole: it is how the owner judges the detector before use."""
    if not controls(session).enabled:
        raise _switched_off("AI is switched off.")

    return _configured_provider()


def _switched_off(detail: str) -> ServiceUnavailableError:
    return ServiceUnavailableError(detail, code="ai_switched_off")


def _configured_provider() -> AiProvider:
    try:
        return get_provider()
    except AiError as error:
        raise ServiceUnavailableError(error.detail, code=error.code) from error


# ── Health ──────────────────────────────────────────────────────────────────────────────────────
def store_health(
    session: Session,
    state: AiState,
    detail: str | None,
    capabilities: dict[str, Any] | None = None,
) -> None:
    values: dict[str, Any] = {"state": state, "detail": detail, "checked_at": utc_now()}

    if capabilities is not None:
        values["capabilities"] = capabilities

    session.execute(
        insert(Health)
        .values(id=SINGLE_ROW, **values)
        .on_conflict_do_update(index_elements=[Health.id], set_=values)
    )


def is_ready(session: Session) -> bool:
    """Whether the last health check found the AI ready."""
    health = session.get(Health, SINGLE_ROW)

    return health is not None and health.state == AiState.READY


def note_failure(session: Session, error: AiError) -> None:
    """A slow or unusable reply says nothing about whether the server is there."""
    if error.state is not AiState.UNKNOWN:
        store_health(session, error.state, error.detail)


def check_health(*, test_reply: bool = False) -> tuple[AiState, str | None, dict[str, Any] | None]:
    """Asks the provider how it is. Holds no transaction while waiting.

    With ``test_reply`` it also records whether the model manages a schema-checked JSON reply.
    """
    try:
        provider = get_provider()
    except AiError as error:
        off = ProviderKind(get_settings().ai_provider) is ProviderKind.OFF
        return (AiState.SWITCHED_OFF if off else error.state), error.detail, None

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
    checked_at: Any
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
    kind = ProviderKind(settings.ai_provider)
    health = session.get(Health, SINGLE_ROW)
    state = AiState(health.state) if health else AiState.UNKNOWN

    if kind is ProviderKind.OFF or not controls(session).enabled:
        state = AiState.SWITCHED_OFF

    sample = kind is ProviderKind.FAKE
    real = kind is ProviderKind.OPENAI_COMPATIBLE
    newest = select(Run).order_by(Run.created_at.desc(), Run.id.desc()).limit(1)

    return Status(
        name="Sample AI" if sample else settings.ai_display_name,
        provider_kind=kind,
        text_model=settings.ai_text_model if real else None,
        vision_model=settings.ai_vision_model if real else None,
        sample=sample,
        state=state,
        detail=health.detail if health else None,
        checked_at=health.checked_at if health else None,
        capabilities=health.capabilities if health else None,
        queued=_queued_per_lane(session),
        last_run=session.execute(newest).scalar_one_or_none(),
        last_error=session.execute(newest.where(Run.error.is_not(None))).scalar_one_or_none(),
    )

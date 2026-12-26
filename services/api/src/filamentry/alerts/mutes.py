"""Muting a kind. A muted kind is still recorded; it only leaves the inbox and the bell.

A time limit is read when needed, so no job has to end a mute. It is a time of the printer source
that was on when the owner chose it.
"""

from collections.abc import Callable
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import CHANGED_SINCE, ActivityEvent, Actor, UndoRule
from filamentry.alerts import history, history_text, sources
from filamentry.alerts.contracts import (
    KIND_OF_CATEGORY,
    PRINT_END_CATEGORIES,
    AlertKind,
)
from filamentry.alerts.models import Incident, KindChoice, NotedResult
from filamentry.core.errors import ChangedElsewhereError, InvalidInputError


def is_muted(choice: KindChoice | None, clocks: sources.Clocks) -> bool:
    if choice is None or not choice.muted:
        return False

    now = clocks.source if choice.until_on_recording else clocks.real

    return choice.muted_until is None or choice.muted_until > now


def choices(session: Session) -> dict[AlertKind, KindChoice]:
    return {AlertKind(row.kind): row for row in session.scalars(select(KindChoice))}


def muted_kinds(session: Session) -> set[AlertKind]:
    clocks = sources.clocks(session)

    return {kind for kind, choice in choices(session).items() if is_muted(choice, clocks)}


def muted_categories(kinds: set[AlertKind]) -> list[str]:
    return [category for category, kind in KIND_OF_CATEGORY.items() if kind in kinds]


def _lock_print(session: Session, attempt_id: UUID) -> None:
    """Muting until a print ends and that end itself run one after the other."""
    session.execute(
        select(func.pg_advisory_xact_lock(func.hashtextextended(f"alerts-print:{attempt_id}", 0)))
    )


_is_print_running: Callable[[Session, UUID], bool] | None = None


def answer_running_prints_with(is_running: Callable[[Session, UUID], bool]) -> None:
    """See ``service.answer_running_prints_with``."""
    global _is_print_running
    _is_print_running = is_running


def _has_ended(session: Session, attempt_id: UUID) -> bool:
    """Whether this print's end was reported or noted: no later event would end a mute."""
    if session.get(NotedResult, attempt_id) is not None:
        return True

    ended = select(Incident.id).where(
        Incident.attempt_id == attempt_id, Incident.category.in_(PRINT_END_CATEGORIES)
    )

    return session.scalars(ended.limit(1)).first() is not None


def set_choice(
    session: Session,
    actor: Actor,
    kind: AlertKind,
    *,
    muted: bool,
    until: datetime | None,
    attempt_id: UUID | None,
    version: int,
) -> None:
    """Mutes or unmutes a kind. Asking for what already holds changes nothing."""
    clocks = sources.clocks(session)

    if muted and until is not None and until <= clocks.source:
        raise InvalidInputError("The end of the muting has to lie ahead.", code="mute_end_passed")

    session.execute(
        select(func.pg_advisory_xact_lock(func.hashtextextended(f"alerts-kind:{kind}", 0)))
    )
    choice = session.get(KindChoice, kind, populate_existing=True)
    was_muted = is_muted(choice, clocks)

    if not muted:
        until = None
        attempt_id = None

    if muted == was_muted and (
        not muted
        or (
            choice is not None
            and (choice.muted_until, choice.until_attempt_id) == (until, attempt_id)
        )
    ):
        return

    if attempt_id is not None:
        _lock_print(session, attempt_id)

        if _has_ended(session, attempt_id):
            raise InvalidInputError("That print has already ended.", code="print_already_ended")

        # Nothing would ever end a mute that waits for a print that isn't there.
        if _is_print_running is not None and not _is_print_running(session, attempt_id):
            raise InvalidInputError("That print is not running.", code="print_not_running")

    current_version = 0 if choice is None else choice.version

    if version != current_version:
        raise ChangedElsewhereError(current_version)

    before = _values(choice if was_muted else None)

    if choice is None:
        choice = KindChoice(kind=kind, muted=muted)
        session.add(choice)

    choice.muted = muted
    choice.muted_until = until
    choice.until_attempt_id = attempt_id
    choice.until_on_recording = clocks.recording is not None
    session.flush()

    after = _values(choice if muted else None)
    words = (
        history_text.kind_muted(
            kind, until=until, until_print_ends=attempt_id is not None, now=clocks.source
        )
        if muted
        else history_text.kind_unmuted(kind)
    )
    value = history.muted_value(kind)
    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="alert_kind.muted" if muted else "alert_kind.unmuted",
            # A kind has no ID of its own; this is what puts the entry under "Alerts".
            target_type="alert",
            target_id=None,
            target_label=history_text.KINDS[kind],
            sentence=words.sentence,
            detail=words.detail,
            facts={"kind": kind},
            changes={
                name: {"from": before[name], "to": after[name]}
                for name in after
                if before[name] != after[name]
            },
            undo=UndoRule(possible=True, depends_on=(value,)),
            ends_undo={value: CHANGED_SINCE},
        ),
    )


def _values(choice: KindChoice | None) -> dict[str, bool | str | None]:
    """What an undo has to put back; None for a kind that is on."""
    if choice is None:
        return {"muted": False, "muted_until": None, "until_attempt_id": None}

    return {
        "muted": True,
        "muted_until": choice.muted_until.isoformat() if choice.muted_until else None,
        "until_attempt_id": str(choice.until_attempt_id) if choice.until_attempt_id else None,
    }


def kinds_muted_until_end_of(session: Session, attempt_id: UUID) -> list[AlertKind]:
    kinds = session.scalars(
        select(KindChoice.kind)
        .where(KindChoice.until_attempt_id == attempt_id, KindChoice.muted)
        .order_by(KindChoice.kind)
    )

    return [AlertKind(kind) for kind in kinds]


def end_print_mutes(session: Session, attempt_id: UUID) -> None:
    """A mute "until this print ends" ends when the end of that print is reported or noted."""
    _lock_print(session, attempt_id)

    for choice in session.scalars(
        select(KindChoice).where(KindChoice.until_attempt_id == attempt_id)
    ):
        choice.muted = False
        choice.until_attempt_id = None

"""Muting a kind. A muted kind is still recorded; it only leaves the inbox and the bell.

A time limit is read when needed, so no job has to end a mute. It is a time of the printer source
that was on when the owner chose it.
"""

from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import (
    CHANGED_SINCE,
    NOT_OFFERED,
    ActivityEvent,
    Actor,
    UndoRule,
)
from filamentry.alerts import history, history_text, sources
from filamentry.alerts.contracts import (
    KIND_OF_CATEGORY,
    PRINT_END_CATEGORIES,
    AlertKind,
)
from filamentry.alerts.models import Incident, KindChoice, NotedResult
from filamentry.core.errors import ChangedElsewhereError, InvalidInputError
from filamentry.core.undo import UndoEffect

_PRINT_OVER = "print_already_ended"
_TIME_OVER = "mute_end_passed"
# Of an undo: the mute that it would take away ended by itself.
_MUTE_OVER = "mute_ended"


def is_muted(choice: KindChoice | None, clocks: sources.Clocks) -> bool:
    if choice is None or not choice.muted:
        return False

    return not _has_passed(choice.muted_until, clocks, on_recording=choice.until_on_recording)


def _has_passed(until: datetime | None, clocks: sources.Clocks, *, on_recording: bool) -> bool:
    now = clocks.source if on_recording else clocks.real

    return until is not None and until <= now


def choices(session: Session) -> dict[AlertKind, KindChoice]:
    return {AlertKind(row.kind): row for row in session.scalars(select(KindChoice))}


def muted_kinds(session: Session) -> set[AlertKind]:
    clocks = sources.clocks(session)

    return {kind for kind, choice in choices(session).items() if is_muted(choice, clocks)}


def muted_categories(kinds: set[AlertKind]) -> list[str]:
    return [category for category, kind in KIND_OF_CATEGORY.items() if kind in kinds]


def _lock_kind(session: Session, kind: AlertKind) -> None:
    session.execute(
        select(func.pg_advisory_xact_lock(func.hashtextextended(f"alerts-kind:{kind}", 0)))
    )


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


def _check_runs(session: Session, attempt_id: UUID) -> None:
    """A mute can only wait for a print that will still end. The caller holds the lock on it."""
    if _has_ended(session, attempt_id):
        raise InvalidInputError("That print has already ended.", code=_PRINT_OVER)

    # Nothing would ever end a mute that waits for a print that isn't there.
    if _is_print_running is not None and not _is_print_running(session, attempt_id):
        raise InvalidInputError("That print is not running.", code="print_not_running")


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
        raise InvalidInputError("The end of the muting has to lie ahead.", code=_TIME_OVER)

    _lock_kind(session, kind)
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
        _check_runs(session, attempt_id)

    current_version = 0 if choice is None else choice.version

    if version != current_version:
        raise ChangedElsewhereError(current_version)

    before = _values(choice if was_muted else None)
    stored_before = _stored(choice if was_muted else None)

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
            facts={
                "kind": kind,
                "before": stored_before,
                "after": _stored(choice if muted else None),
            },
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
    """What the owner chose; None for a kind that is on."""
    if choice is None:
        return {"muted": False, "muted_until": None, "until_attempt_id": None}

    return {
        "muted": True,
        "muted_until": (
            choice.muted_until.astimezone(UTC).isoformat() if choice.muted_until else None
        ),
        "until_attempt_id": str(choice.until_attempt_id) if choice.until_attempt_id else None,
    }


def _stored(choice: KindChoice | None) -> dict[str, bool | str | None]:
    """What an undo has to put back: also by which clock the time counts."""
    on_recording = choice is not None and choice.until_on_recording

    return {**_values(choice), "until_on_recording": on_recording}


def has_undo_facts(facts: Mapping[str, Any]) -> bool:
    return {"kind", "before", "after"} <= facts.keys()


def undo(session: Session, actor: Actor, event_id: UUID) -> UndoEffect:
    """Takes back muting a kind or turning it on again. Undoing that one puts it back.

    Time passing makes no entry, so the history can still offer an undo that is refused here:
    ``mute_ended`` when the mute that it would take away is over, and ``mute_end_passed``,
    ``print_already_ended`` or ``print_not_running`` when the one that it would bring back is.
    """
    facts = activity.get_event(session, event_id).facts

    # An entry from before these facts were kept.
    if not has_undo_facts(facts):
        raise history.cannot_be_undone(NOT_OFFERED)

    kind = AlertKind(facts["kind"])
    left, earlier = facts["after"], facts["before"]

    # The same lock order as a choice: the kind, then the print it waits for.
    _lock_kind(session, kind)

    for attempt_id in sorted({left["until_attempt_id"], earlier["until_attempt_id"]} - {None}):
        _lock_print(session, UUID(attempt_id))

    entry = activity.require_undoable(session, event_id)
    clocks = sources.clocks(session)
    choice = session.get(KindChoice, kind, populate_existing=True)

    if choice is None:
        raise history.cannot_be_undone(CHANGED_SINCE)

    # Nobody turned it on, because that has an entry.
    if left["muted"] and not is_muted(choice, clocks):
        raise history.cannot_be_undone(_MUTE_OVER)

    if _stored(choice if is_muted(choice, clocks) else None) != left:
        raise history.cannot_be_undone(CHANGED_SINCE)

    _check_not_over(session, earlier, choice, clocks)
    until = _until(earlier)
    choice.muted = earlier["muted"]
    choice.muted_until = until
    choice.until_attempt_id = _attempt_id(earlier)
    choice.until_on_recording = earlier["until_on_recording"]
    session.flush()

    until_when = None
    detail = "On again."

    if choice.muted:
        until_when = history_text.kind_muted(
            kind,
            until=until,
            until_print_ends=choice.until_attempt_id is not None,
            now=clocks.source,
        ).detail
        detail = history_text.muted_again(
            until=until,
            until_print_ends=choice.until_attempt_id is not None,
            now=clocks.source,
        )

    words = activity.undo_text(session, event_id, change=until_when)
    changes = history.taken_back(entry)
    undone_id = activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="alert_kind.undone",
            target_type=entry.target_type,
            target_id=None,
            target_label=entry.target_label,
            sentence=words.sentence,
            detail=words.detail,
            facts={"kind": kind, "before": left, "after": earlier},
            changes=changes,
            undoes_event_id=event_id,
        ),
    )

    return UndoEffect(undone_id, changes, facts={"detail": detail})


def _check_not_over(
    session: Session, values: dict[str, Any], choice: KindChoice, clocks: sources.Clocks
) -> None:
    """``values`` is the mute that would come back. A refusal says how ``choice`` stays."""
    if _has_passed(_until(values), clocks, on_recording=values["until_on_recording"]):
        raise history.cannot_be_undone(_TIME_OVER, kind_now=_kind_now(choice, clocks))

    attempt_id = _attempt_id(values)

    if attempt_id is None:
        return

    try:
        _check_runs(session, attempt_id)
    except InvalidInputError as error:
        raise history.cannot_be_undone(error.code, kind_now=_kind_now(choice, clocks)) from error


def _kind_now(choice: KindChoice, clocks: sources.Clocks) -> dict[str, bool | str | None]:
    """``muted``, ``muted_until`` and ``until_attempt_id`` as in ``KindChoiceView``.

    Both empty on a muted kind: without an end. ``now`` is the time by which ``muted_until``
    counts, which is that of the recording for the demo: the page needs it to say "tomorrow".
    """
    now = clocks.source if choice.until_on_recording else clocks.real

    return {**_values(choice if is_muted(choice, clocks) else None), "now": now.isoformat()}


def _until(values: dict[str, Any]) -> datetime | None:
    return datetime.fromisoformat(values["muted_until"]) if values["muted_until"] else None


def _attempt_id(values: dict[str, Any]) -> UUID | None:
    return UUID(values["until_attempt_id"]) if values["until_attempt_id"] else None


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

"""A weighing that also says what a print used: "Yes" on "Save the 44 g with that print?" (D4, H6).

The weighing, the use of the print, its reported result and the end of its reservation are one act.
It makes two entries in the history, one of the spool and one of the print, which are one step of
the owner: both have the same request, and undoing one of them undoes the other.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import (
    ActivityEntry,
    ActivityEvent,
    ActivityFilter,
    Actor,
)
from filamentry.activity.sentences import amount, change
from filamentry.core.errors import ConflictError, NotFoundError
from filamentry.core.signals import Provenance
from filamentry.printer import facts, filament_use, history, history_text
from filamentry.printer.answers import answer_changes
from filamentry.printer.completion import (
    Confirmation,
    ContentResult,
    confirm,
    proposed_copies,
)
from filamentry.printer.completion_history import Confirmed, ended_by
from filamentry.printer.contents import contents_of
from filamentry.printer.contracts import AttemptState, WeighedPrint
from filamentry.printer.history import About
from filamentry.printer.history_format import joined
from filamentry.printer.history_reservations import Reservations
from filamentry.printer.history_subject import subject_of
from filamentry.printer.models import Attempt
from filamentry.spools import service as spools
from filamentry.spools.administration import NewReading, ReadingResult, UsageSuggestion
from filamentry.spools.contracts import SETTLEMENT_NUMBER_FACT, UsageLine
from filamentry.spools.history_contracts import UndoOutcome
from filamentry.spools.print_contracts import VoidReason

# In the entry of the print: the entry of the weighing that it was saved with.
_WEIGHED_WITH = "weighed_with"

_WEIGHED = ("spool.weighed",)
_USED = ("ledger.consumed",)

# Both entries are among the newest of their spool and print.
_LOOK_BACK = 50


def confirm_from_weighing(
    session: Session,
    actor: Actor,
    spool_id: UUID,
    attempt_id: UUID,
    reading: NewReading,
    request_key: str,
) -> WeighedPrint:
    """Saves the weighing, and what it shows as the use of this print, with its reported result.

    Only the owner's "Yes" may call this. A print with two spools is settled for this one only.
    When the print was confirmed for this spool in the meantime, the weighing alone is saved
    (``used_g`` None). Raises ConflictError (``print_not_measured``) when the weighing doesn't say
    what the print used; then nothing is saved.
    """
    # Prints, then plan runs, then spools. The weighing itself would lock its spool first.
    attempt = _locked_print(session, attempt_id)
    filament_use.report(session, attempt)
    filament_use.lock_spools(session, attempt.planned_run_id)

    if _is_confirmed_for(attempt, spool_id):
        result = spools.record_reading(session, actor, spool_id, reading)

        return _answer(attempt, result, used_g=None)

    result = spools.record_reading(session, actor, spool_id, reading)
    used_g = _used_by(attempt, result.suggestion)
    before = _usage_before(attempt)
    was_reported = attempt.reported_to_library
    weighing = _entry_of_weighing(session, spool_id, result)
    confirmed = _use(session, actor, attempt, spool_id, used_g, request_key)
    _record(session, actor, attempt, spool_id, used_g, confirmed, before, weighing, was_reported)

    return _answer(attempt, result, used_g)


def _locked_print(session: Session, attempt_id: UUID) -> Attempt:
    attempt = session.get(Attempt, attempt_id, with_for_update=True)

    if attempt is None or attempt.merged_into_id is not None:
        raise NotFoundError("This print does not exist.")

    return attempt


def _answer(attempt: Attempt, result: ReadingResult, used_g: Decimal | None) -> WeighedPrint:
    return WeighedPrint(
        attempt_id=attempt.id,
        name=attempt.label,
        reading=result,
        used_g=used_g,
        is_complete=attempt.settlement_complete,
    )


def _is_confirmed_for(attempt: Attempt, spool_id: UUID) -> bool:
    if not attempt.usage_confirmed:
        return False

    of_spool = [line for line in attempt.usage_lines if line["spool_id"] == str(spool_id)]

    # Two colours can come from one spool: while one of them is open, the spool isn't confirmed.
    has_all_grams = bool(of_spool) and all(line["grams"] is not None for line in of_spool)

    return attempt.settlement_complete or has_all_grams


def _used_by(attempt: Attempt, suggestion: UsageSuggestion | None) -> Decimal:
    is_this_one = suggestion is not None and [one.attempt_id for one in suggestion.prints] == [
        attempt.id
    ]

    if suggestion is None or not is_this_one:
        raise ConflictError(
            "This weighing doesn't show what that print used.", code="print_not_measured"
        )

    return suggestion.used_g


# --- The use of the print -------------------------------------------------------------------------


def _use(
    session: Session,
    actor: Actor,
    attempt: Attempt,
    spool_id: UUID,
    used_g: Decimal,
    request_key: str,
) -> Confirmed:
    """As if the owner had filled in the form: the grams, and the usual answer for its parts."""
    form = Confirmation(
        outcome=AttemptState(attempt.state),
        lines=_lines(session, attempt, spool_id, used_g),
        contents=tuple(
            ContentResult(row.revision_id, *proposed_copies(attempt.state, row.copies))
            for row in contents_of(session, attempt.id)
            # A part the owner already counted keeps that answer.
            if row.good is None and row.failed is None
        ),
        corrects=attempt.settlement_number if attempt.usage_confirmed else None,
    )

    return confirm(session, actor, attempt, form, request_key, record_event=False)


def _lines(
    session: Session, attempt: Attempt, spool_id: UUID, used_g: Decimal
) -> tuple[UsageLine, ...]:
    """This spool with its grams. The others stay open, so the print waits for them."""
    if attempt.usage_confirmed:
        lines = _as_usage(attempt.usage_lines)
    else:
        lines = tuple(
            UsageLine(one.spool_id, one.channel, None, Provenance.MANUAL)
            for one in spools.spools_of_print(session, attempt.id)
        )

    channels = {line.channel for line in lines if line.spool_id == spool_id}
    # Of two colours from the same spool, nobody knows how the grams are divided.
    channel = channels.pop() if len(channels) == 1 else None
    others = dict.fromkeys(line for line in lines if line.spool_id != spool_id)

    return (UsageLine(spool_id, channel, used_g, Provenance.MEASURED), *others)


def _as_usage(stored: Sequence[dict[str, Any]]) -> tuple[UsageLine, ...]:
    return tuple(
        UsageLine(
            spool_id=None if line["spool_id"] is None else UUID(line["spool_id"]),
            channel=line["channel"],
            grams=None if line["grams"] is None else Decimal(line["grams"]),
            provenance=Provenance(line["provenance"]),
            after_weigh_in_g=None
            if line["after_weigh_in_g"] is None
            else Decimal(line["after_weigh_in_g"]),
            part_after_unknown=line.get("part_after_unknown", False),
        )
        for line in stored
    )


def _usage_before(attempt: Attempt) -> list[dict[str, Any]] | None:
    """None: nothing was confirmed yet."""
    return list(attempt.usage_lines) if attempt.usage_confirmed else None


# --- History --------------------------------------------------------------------------------------


def _record(
    session: Session,
    actor: Actor,
    attempt: Attempt,
    spool_id: UUID,
    used_g: Decimal,
    confirmed: Confirmed,
    before: list[dict[str, Any]] | None,
    weighing: ActivityEntry,
    was_reported: bool,
) -> None:
    subject = subject_of(session, attempt)
    words = history_text.result_saved(
        actor, subject, confirmed.after, Reservations(), has_grams=True
    )
    spool = history.spool_items(session, [spool_id])[spool_id]
    kept = Reservations(kept=history.reserved_for(session, attempt.planned_run_id))
    detail = joined([words.detail, t"{amount(used_g)} of {spool} used.", *kept.lines])
    usage = spools.usage_value(attempt.id)
    history.log(
        session,
        actor,
        "ledger.consumed",
        attempt,
        About(subject, (spool, *kept.spools), history.planned_run(session, attempt)),
        history_text.Words(words.sentence, detail, words.in_print, words.in_model),
        changes={
            **answer_changes(confirmed.before, confirmed.after),
            "used": change(before, attempt.usage_lines),
        },
        facts={
            history.RESULT_FACT: confirmed.after.state.value,
            SETTLEMENT_NUMBER_FACT: attempt.settlement_number,
            _WEIGHED_WITH: str(weighing.id),
            "spool_id": str(spool_id),
            "used_g": str(used_g),
            "was_reported": was_reported,
        },
        undo=history.while_unchanged(
            usage, history.outcome(attempt.id), history.pieces(attempt.id)
        ),
        ends_undo={**ended_by(attempt, confirmed), **history.changed(usage)},
    )


def _entry_of_weighing(session: Session, spool_id: UUID, result: ReadingResult) -> ActivityEntry:
    entries, _ = activity.list_events(
        session, ActivityFilter(item_ids=(spool_id,), actions=_WEIGHED), limit=_LOOK_BACK
    )

    return next(entry for entry in entries if entry.facts["weigh_in_id"] == str(result.weigh_in_id))


# --- Undo -----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Pair:
    """The step that is taken back on both entries. ``saved`` is the first entry of the print."""

    saved: ActivityEntry
    print_step: UUID
    weighing_step: UUID
    is_undo: bool


def undo_with_print(
    session: Session, actor: Actor, event_id: UUID, *, demo_now: datetime | None = None
) -> UndoOutcome | None:
    """Undoes a weighing that was saved with a print, or puts both back.

    ``event_id`` is the entry of either. None: this entry is not of such a weighing, and nothing
    was done. The print gets the answers it had. Raises what ``spools.service.undo`` raises.
    """
    pair = _pair_of(session, event_id)

    if pair is None or pair.saved.target_id is None:
        return None

    # The step itself, which may be an old one that was undone already.
    activity.require_undoable(session, event_id)

    attempt = _locked_print(session, pair.saved.target_id)
    filament_use.lock_spools(session, attempt.planned_run_id)
    # A later change of the print stands in the way as much as a newer weighing.
    activity.require_undoable(session, pair.print_step)

    if pair.is_undo:
        _take_back(session, actor, attempt, pair)
        _record_undo(session, actor, attempt, pair)

        return spools.undo(session, actor, pair.weighing_step, demo_now=demo_now)

    outcome = spools.undo(session, actor, pair.weighing_step, demo_now=demo_now)
    used_g = Decimal(pair.saved.facts["used_g"])
    spool_id = UUID(pair.saved.facts["spool_id"])
    _use(session, actor, attempt, spool_id, used_g, f"put-back:{pair.print_step}")
    _record_undo(session, actor, attempt, pair)

    return outcome


def _take_back(session: Session, actor: Actor, attempt: Attempt, pair: _Pair) -> None:
    # It can be undone, put back and undone again, so the entry alone doesn't tell them apart.
    key = f"undo:{pair.print_step}:{attempt.settlement_number}"
    before = pair.saved.changes["used"]["from"]
    contents = pair.saved.changes.get("contents")

    if contents is not None:
        _restore_answers(session, attempt, contents["from"])

    if before is not None:
        lines = _as_usage(before)
        form = Confirmation(lines=lines, corrects=attempt.settlement_number)
        confirm(session, actor, attempt, form, key, record_event=False)

        return

    spools.void_usage(session, attempt.id, key, because=VoidReason.UNDONE)
    attempt.usage_confirmed = False
    attempt.settlement_complete = False
    attempt.settlement_number = None
    attempt.usage_lines = []
    filament_use.report(session, attempt)

    if pair.saved.facts["was_reported"]:
        facts.report(session, attempt)
    else:
        facts.take_back(session, attempt)


def _restore_answers(session: Session, attempt: Attempt, answers: dict[str, Any]) -> None:
    for row in contents_of(session, attempt.id):
        answer = answers.get(str(row.revision_id))

        if answer is not None:
            row.good = answer["good"]
            row.failed = answer["failed"]


def _record_undo(session: Session, actor: Actor, attempt: Attempt, pair: _Pair) -> None:
    words = activity.undo_text(session, pair.print_step)
    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="ledger.undone" if pair.is_undo else "ledger.put_back",
            target_type="attempt",
            target_id=attempt.id,
            target_label=attempt.label,
            sentence=words.sentence,
            detail=words.detail,
            undoes_event_id=pair.print_step,
        ),
    )


def _pair_of(session: Session, event_id: UUID) -> _Pair | None:
    """Follows the entry back to where it started, and the same number of steps on its partner."""
    entry = activity.get_event(session, event_id)
    steps = 0

    while entry.undoes_event_id is not None:
        entry = activity.get_event(session, entry.undoes_event_id)
        steps += 1

    saved = _saved_with(session, entry)

    if saved is None:
        return None

    is_undo = steps % 2 == 0
    weighing_id = UUID(saved.facts[_WEIGHED_WITH])

    return _Pair(
        saved=saved,
        print_step=_step_to_take_back(session, saved.id, is_undo=is_undo),
        weighing_step=_step_to_take_back(session, weighing_id, is_undo=is_undo),
        is_undo=is_undo,
    )


def _saved_with(session: Session, entry: ActivityEntry) -> ActivityEntry | None:
    if entry.action in _USED:
        return entry if _WEIGHED_WITH in entry.facts else None

    if entry.action not in _WEIGHED or entry.target_id is None:
        return None

    entries, _ = activity.list_events(
        session, ActivityFilter(item_ids=(entry.target_id,), actions=_USED), limit=_LOOK_BACK
    )

    return next((one for one in entries if one.facts.get(_WEIGHED_WITH) == str(entry.id)), None)


def _step_to_take_back(session: Session, root_id: UUID, *, is_undo: bool) -> UUID:
    """The entry itself, or to put it back the undo that counts now."""
    undone_by = activity.get_event(session, root_id).undo.by_event_id

    return root_id if is_undo or undone_by is None else undone_by

"""Apply measured grams independently. Keep the paired Undo of older clients."""

from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal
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
from filamentry.core.idempotency import fingerprint
from filamentry.core.quantities import format_decimal
from filamentry.core.signals import Provenance
from filamentry.printer import filament_use, history, history_text, same_print, start_estimates
from filamentry.printer.completion import confirm, take_back, undo_measured_use
from filamentry.printer.completion_history import Confirmed
from filamentry.printer.contents import contents_of
from filamentry.printer.contracts import AttemptState, OwnerResult, WeighedPrint
from filamentry.printer.form_places import NOTHING_ASKED
from filamentry.printer.history import About
from filamentry.printer.history_subject import subject_of
from filamentry.printer.models import Attempt
from filamentry.printer.pieces import all_pieces, proposed_copies
from filamentry.printer.results import outcome_of
from filamentry.printer.saved_form import Confirmation, ContentResult, as_usage
from filamentry.spools import service as spools
from filamentry.spools.administration import NewReading, ReadingResult
from filamentry.spools.contracts import SETTLEMENT_NUMBER_FACT, LineEffect, Settlement, UsageLine
from filamentry.spools.history_contracts import UndoOutcome
from filamentry.spools.print_contracts import Measured, SpoolChange, VoidReason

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
    """An old client's explicit Yes links grams and weight for Undo, never results or pieces."""
    attempt = _locked_print(session, attempt_id)
    filament_use.lock_spools(session, attempt.planned_run_id)
    filament_use.report(session, attempt)

    if _is_confirmed_for(attempt, spool_id):
        result = spools.record_reading(session, actor, spool_id, reading)
        return _answer(attempt, result, used_g=None)

    # A stale Yes must leave neither a reading nor a usage entry behind.
    with session.begin_nested():
        result = spools.record_reading(
            session, actor, spool_id, replace(reading, saved_with_print=True)
        )
        session.flush()
        found = offer_measurement(session, result)
        if found is None or found.attempt_id != attempt_id:
            raise _changed()

        weighing = _entry_of_weighing(session, spool_id, result)
        _apply(session, actor, attempt, found, request_key, paired_with=weighing.id)

    return _answer(attempt, result, found.used_g)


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


def _entry_of_weighing(session: Session, spool_id: UUID, result: ReadingResult) -> ActivityEntry:
    entries, _ = activity.list_events(
        session, ActivityFilter(item_ids=(spool_id,), actions=_WEIGHED), limit=_LOOK_BACK
    )

    return next(entry for entry in entries if entry.facts["weigh_in_id"] == str(result.weigh_in_id))


@dataclass(frozen=True)
class Measurement:
    attempt_id: UUID
    name: str | None
    spool_id: UUID
    used_g: Decimal
    version: int
    basis: str
    weigh_in_id: UUID


def offer_measurement(session: Session, reading: ReadingResult) -> Measurement | None:
    """Only the new, counted reading can offer grams. Never turn a guess into a measurement."""
    suggestion = reading.suggestion
    if (
        reading.weigh_in_id is None
        or not reading.is_latest
        or reading.not_counted is not None
        or suggestion is None
        or suggestion.includes_estimates
        or len(suggestion.prints) != 1
    ):
        return None

    attempt_id = suggestion.prints[0].attempt_id
    attempt = session.get(Attempt, attempt_id) if attempt_id is not None else None
    if attempt is None:
        return None

    found = _measurement(session, attempt, reading.weigh_in_id)
    if found and found.spool_id == reading.spool_id and found.used_g == suggestion.used_g:
        return found

    return None


def _measurement(session: Session, attempt: Attempt, weigh_in_id: UUID) -> Measurement | None:
    if (
        attempt.state == AttemptState.RUNNING
        or attempt.removed_at is not None
        or attempt.merged_into_id is not None
        or attempt.waiting_because is not None
        or same_print.open_questions(session, attempt)
    ):
        return None

    for spool_id, measured in spools.measured_by_weighing(session, attempt.id).items():
        if not isinstance(measured, Measured):
            continue

        anchor = spools.explain_balance(session, spool_id).anchor
        if anchor is None or anchor.id != weigh_in_id or anchor.provenance != Provenance.MEASURED:
            continue

        # A loss since a mid-print weighing is only the last part, never the whole print.
        if spools.used_before_weighing(session, attempt.id, spool_id) is not None:
            return None

        # A single scale loss covers an entire spool, including several channels.
        # Never erase a split, or contradict grams the owner already accounted for.
        lines = [line for line in as_usage(attempt.usage_lines) if line.spool_id == spool_id]
        known = sum((line.grams for line in lines if line.grams is not None), Decimal(0))
        if (
            (lines and all(line.grams is not None for line in lines))
            or known > measured.used_g
            or any(line.after_weigh_in_g is not None or line.part_after_unknown for line in lines)
        ):
            return None

        stock = spools.get_spool(session, spool_id)
        if stock.tare_is_guess or stock.stock.simulated != attempt.simulated:
            return None

        basis = fingerprint(
            {
                "reading": anchor.id,
                "spool": spool_id,
                "revision": stock.stock.stock_revision,
                "attempt": attempt.id,
                "version": attempt.version,
                "settlement": attempt.settlement_number,
                "used": format_decimal(measured.used_g),
            }
        )
        return Measurement(
            attempt_id=attempt.id,
            name=attempt.label,
            spool_id=spool_id,
            used_g=measured.used_g,
            version=attempt.version,
            basis=basis,
            weigh_in_id=weigh_in_id,
        )

    return None


def _changed() -> ConflictError:
    return ConflictError(
        "This reading no longer shows what that print used. Check the print’s grams.",
        code="print_not_measured",
    )


def apply_measurement(
    session: Session,
    actor: Actor,
    weigh_in_id: UUID,
    attempt_id: UUID,
    *,
    version: int,
    basis: str,
    request_key: str,
) -> tuple[Decimal, UUID]:
    """Re-read the ledger under the print, run and spool locks before using its evidence."""
    attempt = _locked_print(session, attempt_id)
    filament_use.lock_spools(session, attempt.planned_run_id)
    filament_use.report(session, attempt)
    session.flush()
    found = _measurement(session, attempt, weigh_in_id)
    if found is None or found.version != version or found.basis != basis:
        raise _changed()

    event_id = _apply(session, actor, attempt, found, request_key)
    return found.used_g, event_id


def _apply(
    session: Session,
    actor: Actor,
    attempt: Attempt,
    found: Measurement,
    request_key: str,
    *,
    paired_with: UUID | None = None,
) -> UUID:
    before = list(attempt.usage_lines) if attempt.usage_confirmed else None
    lines = _lines(session, attempt, found.spool_id, found.used_g)
    with session.begin_nested():
        _settle_use(session, actor, attempt, lines, request_key, measured_spool=found.spool_id)

    subject = subject_of(session, attempt)
    spool = history.spool_items(session, [found.spool_id])[found.spool_id]
    usage = spools.usage_value(attempt.id)
    evidence = (
        {_WEIGHED_WITH: str(paired_with)}
        if paired_with is not None
        else {"measured_by": str(found.weigh_in_id)}
    )
    return history.log(
        session,
        actor,
        "ledger.consumed" if before is None or paired_with else "ledger.corrected",
        attempt,
        About(subject, (spool,), history.planned_run(session, attempt)),
        history_text.Words(t"{subject.print} used {amount(found.used_g)} from {spool}"),
        changes={"used": change(before, attempt.usage_lines)},
        facts={
            SETTLEMENT_NUMBER_FACT: attempt.settlement_number,
            **evidence,
            "spool_id": str(found.spool_id),
            "used_g": str(found.used_g),
        },
        undo=history.while_unchanged(usage, history.link(attempt.id)),
        ends_undo=history.changed(usage),
    )


def _settle_use(
    session: Session,
    actor: Actor,
    attempt: Attempt,
    lines: tuple[UsageLine, ...],
    request_key: str,
    *,
    measured_spool: UUID | None = None,
) -> None:
    settled = spools.settle_attempt(
        session,
        actor,
        Settlement(
            attempt_id=attempt.id,
            planned_run_id=attempt.planned_run_id,
            times=filament_use.times_of(attempt),
            lines=start_estimates.with_estimates(session, attempt, lines),
            request_key=f"{attempt.id}:{request_key}",
            corrects=attempt.settlement_number,
            simulated=attempt.simulated,
            label=attempt.label,
            record_event=False,
        ),
    )
    # A weighing after the print already contains this use. Reject any other placement.
    if not settled.changed or (
        measured_spool is not None
        and not any(
            line.spool_id == measured_spool and line.effect == LineEffect.ALREADY_WEIGHED
            for line in settled.lines
        )
    ):
        raise _changed()

    attempt.usage_confirmed = True
    filament_use.read_usage_again(session, attempt)
    filament_use.report(session, attempt)


# Only for replaying a historical combined Undo.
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
        lines=_lines(session, attempt, spool_id, used_g),
        contents=tuple(
            ContentResult(row.revision_id, *proposed_copies(outcome_of(attempt), row.copies))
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
        lines = as_usage(attempt.usage_lines)
    else:
        lines = tuple(
            UsageLine(one.spool_id, one.channel, None, Provenance.MANUAL)
            for one in spools.spools_of_print(session, attempt.id)
        )

    channels = {line.channel for line in lines if line.spool_id == spool_id}
    # Of two colours from the same spool, nobody knows how the grams are divided.
    channel = channels.pop() if len(channels) == 1 else None
    others = [line for line in lines if line.spool_id != spool_id]

    return (UsageLine(spool_id, channel, used_g, Provenance.MEASURED), *others)


def _undo_measurement(session: Session, actor: Actor, event_id: UUID) -> UndoOutcome | None:
    entry = activity.get_event(session, event_id)
    undo = True
    while entry.undoes_event_id is not None:
        entry = activity.get_event(session, entry.undoes_event_id)
        undo = not undo

    if "measured_by" not in entry.facts or entry.target_id is None:
        return None

    attempt = _locked_print(session, entry.target_id)
    filament_use.lock_spools(session, attempt.planned_run_id)
    activity.require_undoable(session, event_id)
    key = f"undo:{event_id}:{attempt.version}"
    amounts = _restore_usage(session, actor, attempt, entry, key, undo=undo)
    words = activity.undo_text(session, event_id)
    step = activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="ledger.undone" if undo else "ledger.put_back",
            target_type="attempt",
            target_id=attempt.id,
            target_label=attempt.label,
            sentence=words.sentence,
            detail=words.detail,
            undoes_event_id=event_id,
        ),
    )
    return UndoOutcome(event_id=step, amounts=amounts)


def _restore_usage(
    session: Session,
    actor: Actor,
    attempt: Attempt,
    entry: ActivityEntry,
    key: str,
    *,
    undo: bool,
) -> tuple[SpoolChange, ...]:
    restore = entry.changes["used"]["from" if undo else "to"]
    amounts: tuple[SpoolChange, ...] = ()
    if restore is None:
        voided = spools.void_usage(session, attempt.id, key, because=VoidReason.UNDONE)
        amounts = voided.went_back
        attempt.usage_confirmed = False
        attempt.usage_lines = []
        attempt.settlement_number = None
        attempt.settlement_complete = False
        filament_use.report(session, attempt)
    else:
        if not undo and "measured_by" in entry.facts:
            evidence = _measurement(session, attempt, UUID(entry.facts["measured_by"]))
            if evidence is None or evidence.used_g != Decimal(entry.facts["used_g"]):
                raise _changed()

        _settle_use(
            session,
            actor,
            attempt,
            as_usage(restore),
            key,
            measured_spool=None if undo else UUID(entry.facts["spool_id"]),
        )

    return amounts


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
    measured = _undo_measurement(session, actor, event_id)
    if measured is None:
        measured = undo_measured_use(session, actor, event_id)
    if measured is not None:
        return measured

    pair = _pair_of(session, event_id)

    if pair is None or pair.saved.target_id is None:
        return None

    # The step itself, which may be an old one that was undone already.
    activity.require_undoable(session, event_id)

    attempt = _locked_print(session, pair.saved.target_id)
    filament_use.lock_spools(session, attempt.planned_run_id)
    # A later change of the print stands in the way as much as a newer weighing.
    activity.require_undoable(session, pair.print_step)

    # Old history may also contain a result and piece counts. Only replay those for
    # entries that actually recorded them. A newer Yes contains just weight and usage.
    historical = "result_before" in pair.saved.facts
    key = f"undo:{pair.print_step}:{attempt.version}"
    if pair.is_undo:
        if historical:
            _take_back(session, actor, attempt, pair)
        else:
            _restore_usage(session, actor, attempt, pair.saved, key, undo=True)
        _record_undo(session, actor, attempt, pair)

        return spools.undo(session, actor, pair.weighing_step, demo_now=demo_now)

    outcome = spools.undo(session, actor, pair.weighing_step, demo_now=demo_now)
    if historical:
        used_g = Decimal(pair.saved.facts["used_g"])
        spool_id = UUID(pair.saved.facts["spool_id"])
        _use(session, actor, attempt, spool_id, used_g, f"put-back:{pair.print_step}")
    else:
        _restore_usage(session, actor, attempt, pair.saved, key, undo=False)
    _record_undo(session, actor, attempt, pair)

    return outcome


def _take_back(session: Session, actor: Actor, attempt: Attempt, pair: _Pair) -> None:
    """The print gets the answers that it had before the weighing."""
    # It can be undone, put back and undone again, so the entry alone doesn't tell them apart.
    key = f"undo:{pair.print_step}:{attempt.settlement_number}"
    used_before = pair.saved.changes["used"]["from"]
    result_before = pair.saved.facts["result_before"]
    take_back(session, actor, attempt, key, VoidReason.UNDONE)

    if result_before is not None:
        form = Confirmation(
            result=OwnerResult(result_before),
            lines=None if used_before is None else as_usage(used_before),
            contents=_contents_before(session, attempt, pair),
        )
        confirm(
            session,
            actor,
            attempt,
            form,
            f"again:{key}",
            record_event=False,
            places=NOTHING_ASKED,
        )

    filament_use.report(session, attempt)


def _contents_before(session: Session, attempt: Attempt, pair: _Pair) -> tuple[ContentResult, ...]:
    """The pieces that were counted then. The entry only has them when it changed them."""
    changed = pair.saved.changes.get("contents")

    if changed is None:
        return all_pieces(session, attempt, OwnerResult(pair.saved.facts["result_before"]))

    return tuple(
        ContentResult(UUID(revision_id), one["good"], one["failed"])
        for revision_id, one in changed["from"].items()
        if one["good"] is not None or one["failed"] is not None
    )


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

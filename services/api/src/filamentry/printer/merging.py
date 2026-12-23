"""One print recorded twice, by hand and by the printer. Only the owner makes it one."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.activity.sentences import change
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError
from filamentry.library import service as library
from filamentry.printer import alerting, facts, history, history_text, matching
from filamentry.printer.answers import answer_changes, answers_of
from filamentry.printer.attempts import PHOTO_HOLDER, for_edit, get_attempt
from filamentry.printer.contents import contents_of, replace_contents
from filamentry.printer.contracts import AttemptOrigin, AttemptState
from filamentry.printer.history import About
from filamentry.printer.history_reservations import Reservations
from filamentry.printer.history_results import Answers
from filamentry.printer.history_subject import print_item, subject_of
from filamentry.printer.history_text import MergedRecord
from filamentry.printer.models import Attempt, AttemptContentRow
from filamentry.spools import service as spools


def _interval(attempt: Attempt) -> tuple[datetime, datetime] | None:
    start = attempt.started_at or attempt.ended_after or attempt.ended_by

    if start is None:
        return None

    return start, attempt.ended_by or utc_now()


def _may_be_one_print(first: Attempt, second: Attempt) -> bool:
    origins = {first.origin, second.origin}
    observed = [item for item in (first, second) if item.observed_job_id is not None]

    if origins - {AttemptOrigin.OBSERVED, AttemptOrigin.MANUAL} or len(observed) != 1:
        return False

    if first.simulated != second.simulated:
        return False

    for name in ("printer_id", "plate_id", "planned_run_id"):
        values = {getattr(first, name), getattr(second, name)} - {None}

        if len(values) > 1:
            return False

    if first.usage_confirmed and second.usage_confirmed:
        return False

    times = _interval(first)
    other = _interval(second)

    if times is None or other is None:
        return False

    return times[0] <= other[1] and other[0] <= times[1]


def merge_candidates(session: Session, attempt: Attempt) -> list[UUID]:
    """Attempts that may describe the same print. Only the owner merges them."""
    times = _interval(attempt)

    if times is None or attempt.origin == AttemptOrigin.IMPORTED:
        return []

    # The time overlap is filtered in the database: lists ask this for every row.
    started = func.coalesce(Attempt.started_at, Attempt.ended_after, Attempt.ended_by)
    ended = func.coalesce(Attempt.ended_by, utc_now())
    opposite = (
        Attempt.observed_job_id.is_(None)
        if attempt.observed_job_id is not None
        else Attempt.observed_job_id.is_not(None)
    )
    others = session.scalars(
        select(Attempt).where(
            opposite,
            started <= times[1],
            ended >= times[0],
            Attempt.id != attempt.id,
            Attempt.merged_into_id.is_(None),
            Attempt.origin != AttemptOrigin.IMPORTED,
            or_(Attempt.printer_id == attempt.printer_id, Attempt.printer_id.is_(None))
            if attempt.printer_id is not None
            else Attempt.id.is_not(None),
        )
    )

    return [other.id for other in others if _may_be_one_print(attempt, other)]


def _is_counted(row: AttemptContentRow) -> bool:
    return row.good is not None or row.failed is not None or row.fit is not None


def _says_how_it_went(session: Session, attempt: Attempt) -> bool:
    """As when confirming: a note alone leaves an unknown result unknown."""
    if attempt.state != AttemptState.ENDED_UNKNOWN or attempt.usage_confirmed:
        return True

    return any(map(_is_counted, contents_of(session, attempt.id)))


def _carry_contents(session: Session, survivor: Attempt, absorbed: Attempt) -> None:
    """Keeps what the owner said about the parts, whichever of the two records holds it."""
    kept = {row.revision_id: row for row in contents_of(session, survivor.id)}
    given = contents_of(session, absorbed.id)

    if not given:
        return

    # The counted record's own copies are the ones its counts refer to.
    only_given_is_counted = any(map(_is_counted, given)) and not any(
        map(_is_counted, kept.values())
    )

    only_given_is_known = absorbed.contents_known and not survivor.contents_known

    if not kept or only_given_is_counted or only_given_is_known:
        copies = {row.revision_id: row.copies for row in given}
        replace_contents(
            session, survivor, copies, known=absorbed.contents_known, keep_results=True
        )
        kept = {row.revision_id: row for row in contents_of(session, survivor.id)}

    for old in given:
        row = kept.get(old.revision_id)

        if row is None:
            continue

        answered = row.good is not None or row.failed is not None
        fits = (old.good or 0) + (old.failed or 0) <= row.copies

        if not answered and fits:
            row.good = old.good
            row.failed = old.failed

        row.fit = row.fit or old.fit

    session.flush()


def _entered_duration(attempt: Attempt) -> int | None:
    """The duration the owner typed in: one that does not simply follow from the times."""
    if attempt.elapsed_s is None:
        return None

    if attempt.started_at is not None and attempt.ended_by is not None:
        from_times_s = int((attempt.ended_by - attempt.started_at).total_seconds())

        if attempt.elapsed_s == from_times_s:
            return None

    return attempt.elapsed_s


def _merged_duration(survivor: Attempt, absorbed: Attempt, observed: Attempt) -> int | None:
    """What the owner entered wins, then what the printer showed, then the logged times."""
    durations = (
        _entered_duration(survivor),
        _entered_duration(absorbed),
        observed.elapsed_s,
        survivor.elapsed_s,
        absorbed.elapsed_s,
    )

    return next((duration for duration in durations if duration is not None), None)


def merge(
    session: Session, actor: Actor, attempt_id: UUID, other_id: UUID, version: int
) -> Attempt:
    """Makes one attempt of a hand-logged and an observed one. The confirmed one survives."""
    # Prints, then spools, then models, each in ID order: see ``completion.confirm``.
    for print_id in sorted({attempt_id, other_id}):
        get_attempt(session, print_id, lock=True)

    attempt = for_edit(session, attempt_id, version)
    other = get_attempt(session, other_id)

    if not _may_be_one_print(attempt, other):
        raise ConflictError("These two cannot be the same print.", code="cannot_merge")

    observed, manual = (attempt, other) if attempt.observed_job_id is not None else (other, attempt)
    survivor, absorbed = (manual, observed) if manual.usage_confirmed else (observed, manual)
    job_id = observed.observed_job_id
    run_id = absorbed.planned_run_id
    match = matching.active_match(session, absorbed.id)
    reported = absorbed.reported_to_library
    before = _BeforeMerge(
        records=(_record_of(attempt), _record_of(other)),
        survivor_answers=answers_of(session, survivor),
        absorbed_answers=answers_of(session, absorbed),
    )
    # Read before the times below change: they tell an entered duration from a computed one.
    elapsed_s = _merged_duration(survivor, absorbed, observed)

    observed_running = observed.state == AttemptState.RUNNING
    observed_end = (observed.ended_after, observed.ended_by)

    matching.unlink_run(session, absorbed)
    absorbed.merged_into_id = survivor.id
    absorbed.observed_job_id = None
    session.flush()

    survivor.observed_job_id = job_id
    survivor.printer_id = observed.printer_id
    survivor.started_at = observed.started_at or manual.started_at
    survivor.notes = survivor.notes or absorbed.notes

    if survivor.photo_file_id is None:
        survivor.photo_file_id = absorbed.photo_file_id
        survivor.photo_media_type = absorbed.photo_media_type

        if survivor.photo_file_id is not None:
            library.hold_file(session, survivor.photo_file_id, PHOTO_HOLDER, survivor.id)

    # What the printer reported wins, unless it never saw the end and the owner did.
    ended_unseen = survivor is observed and observed.state == AttemptState.ENDED_UNKNOWN

    if ended_unseen and manual.state != AttemptState.RUNNING:
        survivor.state = manual.state

    if not observed_running:
        survivor.ended_after, survivor.ended_by = observed_end
    elif survivor.state != AttemptState.RUNNING:
        # The owner already said how it ended: the printer still showing it adds no second print.
        survivor.closed_by_owner = True

    if survivor.state != AttemptState.RUNNING:
        survivor.elapsed_s = elapsed_s

    if run_id is not None and survivor.planned_run_id is None:
        matching.link_run(session, survivor, run_id)

    holds_filament = survivor.state != AttemptState.RUNNING and not survivor.usage_confirmed

    if survivor.planned_run_id is not None and holds_filament:
        spools.await_settlement(session, survivor.planned_run_id, matching.times_of(survivor))

    changed_alerts: tuple[str, ...] = ()
    facts.lock_models(session, [survivor, absorbed])
    unanswered = matching.active_match(session, survivor.id) is None

    if unanswered and match is not None and match.plate_id is not None:
        # Copies the owner counted win over what the plate holds by default.
        is_counted = any(map(_is_counted, contents_of(session, survivor.id)))
        matching.apply_match(
            session,
            actor,
            survivor,
            plate_id=match.plate_id,
            method=matching.BY_OWNER,
            keep_contents=is_counted,
            record_event=False,
        )

    _carry_contents(session, survivor, absorbed)

    survivor.updated_at = utc_now()
    facts.take_back(session, absorbed)

    if reported or survivor.reported_to_library:
        facts.report(session, survivor)

        # Once the owner said how it ended, the alerts of both records are answered.
        if survivor.state != AttemptState.RUNNING and _says_how_it_went(session, survivor):
            changed_alerts = (
                *alerting.print_result_noted(session, actor, survivor),
                *alerting.print_result_noted(session, actor, absorbed),
            )

    _record_merged(session, actor, survivor, absorbed, before, changed_alerts)

    return survivor


# --- History --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class _BeforeMerge:
    records: tuple[MergedRecord, MergedRecord]
    survivor_answers: Answers
    absorbed_answers: Answers


def _record_of(attempt: Attempt) -> MergedRecord:
    return MergedRecord(attempt.started_at, attempt.ended_by)


def _record_merged(
    session: Session,
    actor: Actor,
    survivor: Attempt,
    absorbed: Attempt,
    before: _BeforeMerge,
    changed_alerts: tuple[str, ...],
) -> None:
    subject = subject_of(session, survivor)
    now = answers_of(session, survivor)
    states = (before.survivor_answers.state, before.absorbed_answers.state)
    has_just_ended = AttemptState.RUNNING in states and survivor.state != AttemptState.RUNNING
    kept = Reservations()

    if has_just_ended and not survivor.usage_confirmed:
        kept = Reservations(kept=history.reserved_for(session, survivor.planned_run_id))

    facts = {}

    takes_over_outcome = _takes_over_outcome(before, now)

    if takes_over_outcome and _is_first_result(session, survivor, absorbed):
        facts[history.RESULT_FACT] = now.state.value

    # Counts that came along with an outcome that doesn't count are only in ``changes``.
    is_new_result = takes_over_outcome and not now.is_same_result(before.survivor_answers)

    history.log(
        session,
        actor,
        "attempt.merged",
        survivor,
        About(
            subject,
            (*kept.spools, *history.used_spools(session, survivor)),
            (print_item(absorbed), *history.planned_run(session, survivor)),
        ),
        history_text.prints_merged(
            actor,
            subject,
            before.records,
            merged_at=utc_now(),
            taken_over=now if is_new_result else None,
            not_kept=_result_not_kept(before, now),
            reservations=kept,
        ),
        changes={
            "merged": change(str(absorbed.id), str(survivor.id)),
            **answer_changes(before.survivor_answers, now),
        },
        facts=facts,
        ends_undo=history.changed(
            *history.everything_about(survivor.id),
            *history.everything_about(absorbed.id),
            *changed_alerts,
        ),
    )


def _takes_over_outcome(before: _BeforeMerge, now: Answers) -> bool:
    """Whether the outcome of the absorbed record is the one that now counts for the print."""
    return now.state != AttemptState.RUNNING and before.absorbed_answers.state == now.state


def _is_first_result(session: Session, survivor: Attempt, absorbed: Attempt) -> bool:
    """Whether the owner only said about the absorbed record how the print went.

    An answer that the surviving print already had stays the entry that a correction points to.
    """
    return (
        history.last_result(session, survivor.id) is None
        and history.last_result(session, absorbed.id) is not None
    )


def _result_not_kept(before: _BeforeMerge, now: Answers) -> str | None:
    """What the absorbed record said, when the print now says something else."""
    said = before.absorbed_answers
    said_nothing = said.state in (AttemptState.RUNNING, AttemptState.ENDED_UNKNOWN)

    return None if said_nothing or said.outcome == now.outcome else said.outcome

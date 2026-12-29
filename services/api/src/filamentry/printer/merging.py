"""One print recorded twice. Only the owner makes it one, and a merge never confirms it.

The observed record stays, with the printer's times; of two observed ones the first. What both had
booked goes back, and one saved result becomes the proposal in the form (D6, "Merging two records").
"""

from collections.abc import Collection, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor, LinkedItem, Wording
from filamentry.activity.sentences import change
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError
from filamentry.library import service as library
from filamentry.printer import (
    completion,
    facts,
    filament_use,
    history,
    history_record_text,
    matching,
    releasing,
    same_print,
    start_estimates,
)
from filamentry.printer.attempts import for_edit, get_attempt
from filamentry.printer.contents import contents_of, replace_contents
from filamentry.printer.contracts import AttemptState, WaitingBecause
from filamentry.printer.history import About
from filamentry.printer.history_record_text import MergedRecord
from filamentry.printer.history_reservations import Reservations
from filamentry.printer.history_subject import print_item, subject_of
from filamentry.printer.models import Attempt, AttemptJob, Match
from filamentry.printer.photos import PHOTO_HOLDER
from filamentry.printer.print_acts import Done
from filamentry.printer.print_times import times_as_entered
from filamentry.printer.removing import went_back_on
from filamentry.printer.results import is_by_hand
from filamentry.printer.saved_form import (
    WaitingForm,
    drop_form,
    keep_form,
    saved_form,
    with_open_lines,
)
from filamentry.printer.undo_steps import UndoKind, undoable
from filamentry.spools import service as spools
from filamentry.spools.print_contracts import ReturnReservation, VoidReason


@dataclass(frozen=True)
class _Record:
    """One of the two, as it was before the merge."""

    attempt: Attempt
    form: WaitingForm | None
    match: Match | None
    run_id: UUID | None
    times: MergedRecord

    @property
    def has_result(self) -> bool:
        return self.form is not None and self.form.result is not None

    @property
    def was_linked_by_owner(self) -> bool:
        return (
            self.match is not None
            and self.match.plate_id is not None
            and self.match.confirmed_by == "owner"
        )


def merge(
    session: Session,
    actor: Actor,
    attempt_id: UUID,
    other_id: UUID,
    version: int,
    *,
    other_version: int | None = None,
    keep_result: UUID | None = None,
    request_key: str = "merge",
) -> Done:
    """Makes one print of two. ``keep_result``: of two results, the print whose result goes in the
    form; without it that is refused with ``choose_result``."""
    # Prints, then planned runs and spools, then models, each in ID order.
    pair = {attempt_id, other_id}
    filament_use.hold_prints(session, pair | _waiting_for_an_answer(session, pair))

    for print_id in sorted(pair):
        get_attempt(session, print_id, lock=True)

    attempt = for_edit(session, attempt_id, version)
    other = get_attempt(session, other_id)

    if other_version is not None:
        other.check_version(other_version)

    if other not in same_print.open_questions(session, attempt):
        raise ConflictError("These two cannot be the same print.", code="cannot_merge")

    survivor, absorbed = _who_stays(attempt, other)
    kept, not_kept = _records(session, survivor, absorbed, keep_result)
    others = [
        get_attempt(session, print_id, lock=True)
        for print_id in sorted(_waiting_for_an_answer(session, pair))
    ]
    prints = sorted((survivor, absorbed, *others), key=_by_id)
    filament_use.lock_spools(session, *(one.planned_run_id for one in prints))
    facts.lock_models(session, prints)

    with undoable(session, UndoKind.MERGED, prints) as act:
        went_back = [line for one in (survivor, absorbed) for line in went_back_on(session, one)]
        spools_used = _spools_of(session, not_kept)

        for one in (survivor, absorbed):
            completion.take_back(session, actor, one, f"merge:{request_key}", VoidReason.MERGED)
            matching.unlink_run(session, one, ReturnReservation.ALWAYS)
            drop_form(one)

        _absorb(session, survivor, absorbed)
        _link(session, survivor, kept, not_kept)
        _propose(session, survivor, kept, spools_used)

        filament_use.report(session, absorbed)
        filament_use.report(session, survivor)
        _link_plan(session, survivor, kept, not_kept)
        survivor.updated_at = utc_now()
        act.event_id = _record_merged(
            session, actor, survivor, absorbed, (kept, not_kept), went_back
        )

        # The question about the print that is part of this one now is gone with it.
        for one in others:
            releasing.release(session, actor, one, f"merged:{request_key}", record_event=True)
            filament_use.report(session, one)

    return Done(survivor, act.undo_id)


def _waiting_for_an_answer(session: Session, pair: Collection[UUID]) -> set[UUID]:
    """The prints with a saved result that waits for an answer about one of these two."""
    asked_about = {
        other.id: other
        for print_id in pair
        for other in same_print.open_questions(session, get_attempt(session, print_id))
    }

    return {
        other.id
        for other in asked_about.values()
        if other.id not in pair and other.waiting_because == WaitingBecause.SAME_PRINT
    }


def _by_id(attempt: Attempt) -> UUID:
    return attempt.id


def _who_stays(first: Attempt, second: Attempt) -> tuple[Attempt, Attempt]:
    if is_by_hand(first):
        return second, first

    if is_by_hand(second):
        return first, second

    assert first.started_at is not None  # noqa: S101 - the printer reported both
    assert second.started_at is not None  # noqa: S101
    is_first = (first.started_at, first.id) <= (second.started_at, second.id)

    return (first, second) if is_first else (second, first)


def _records(
    session: Session, survivor: Attempt, absorbed: Attempt, keep_result: UUID | None
) -> tuple[_Record, _Record]:
    """The one whose result is kept goes first; without any result the one that stays."""
    first, second = (_record(session, one) for one in (survivor, absorbed))

    if first.has_result and second.has_result:
        if keep_result not in (survivor.id, absorbed.id):
            raise ConflictError(
                "Both prints have a result. Choose which one to keep.",
                code="choose_result",
                context={
                    "results": [
                        {
                            "attempt_id": str(one.attempt.id),
                            "saved_at": one.form.saved_at.isoformat()
                            if one.form and one.form.saved_at
                            else None,
                        }
                        for one in (first, second)
                    ]
                },
            )

        return (first, second) if keep_result == survivor.id else (second, first)

    return (second, first) if second.has_result else (first, second)


def _record(session: Session, attempt: Attempt) -> _Record:
    ended_at = times_as_entered(attempt).ended_at if is_by_hand(attempt) else attempt.ended_by

    return _Record(
        attempt=attempt,
        form=saved_form(session, attempt, editable=True),
        match=matching.active_match(session, attempt.id),
        run_id=attempt.planned_run_id,
        times=MergedRecord(attempt.started_at, ended_at),
    )


# --- What the merged print has --------------------------------------------------------------------


def _absorb(session: Session, survivor: Attempt, absorbed: Attempt) -> None:
    """The other record is part of this one now. The printer's reports decide whether it runs."""
    absorbed.merged_into_id = survivor.id
    job_id = absorbed.observed_job_id
    absorbed.observed_job_id = None
    session.flush()

    if job_id is not None and survivor.observed_job_id is not None:
        # The printer started it again: the later job says how it goes on, or how it ended.
        session.add(AttemptJob(attempt_id=survivor.id, job_id=survivor.observed_job_id))
        survivor.observed_job_id = job_id
        survivor.state = absorbed.state
        survivor.ended_after = absorbed.ended_after
        survivor.ended_by = absorbed.ended_by
        survivor.elapsed_s = None

    survivor.outside_plan = survivor.outside_plan or absorbed.outside_plan
    survivor.logged_model_id = survivor.logged_model_id or absorbed.logged_model_id
    survivor.notes = survivor.notes or absorbed.notes
    survivor.label = survivor.label or absorbed.label

    if survivor.photo_file_id is None and absorbed.photo_file_id is not None:
        survivor.photo_file_id = absorbed.photo_file_id
        survivor.photo_media_type = absorbed.photo_media_type
        library.hold_file(session, absorbed.photo_file_id, PHOTO_HOLDER, survivor.id)

    session.flush()


def _chosen_link(kept: _Record, not_kept: _Record) -> _Record | None:
    """The plate that the owner chose, else the one linked by itself. Two different choices: that
    of the kept result."""
    records = (kept, not_kept)
    by_owner = [one for one in records if one.was_linked_by_owner]
    with_plate = [one for one in records if one.match is not None and one.match.plate_id]
    answered = [one for one in records if one.match is not None]

    return next(iter((*by_owner, *with_plate, *answered)), None)


def _link(session: Session, survivor: Attempt, kept: _Record, not_kept: _Record) -> None:
    """Without a word in the history, and without saying anything about the pieces."""
    chosen = _chosen_link(kept, not_kept)
    # Counts belong to the contents that they were given for.
    with_contents = next(
        (
            one
            for one in (kept, not_kept)
            if (chosen is None or one.attempt.plate_id == chosen.attempt.plate_id)
            and contents_of(session, one.attempt.id)
        ),
        chosen,
    )

    if with_contents is not None and with_contents.attempt is not survivor:
        copies = {
            row.revision_id: row.copies for row in contents_of(session, with_contents.attempt.id)
        }
        known = with_contents.attempt.contents_known
        replace_contents(session, survivor, copies, known=known)

    if chosen is None or chosen.attempt is survivor or chosen.match is None:
        return

    own = matching.active_match(session, survivor.id)

    if own is not None:
        own.undone_at = utc_now()
        session.flush()

    session.add(
        Match(
            attempt_id=survivor.id,
            plate_id=chosen.match.plate_id,
            method=chosen.match.method,
            evidence=chosen.match.evidence,
            confirmed_by=chosen.match.confirmed_by,
        )
    )
    survivor.plate_id = chosen.match.plate_id
    survivor.start_estimates = chosen.attempt.start_estimates

    if survivor.start_estimates is None:
        start_estimates.keep(session, survivor)

    session.flush()


def _link_plan(session: Session, survivor: Attempt, kept: _Record, not_kept: _Record) -> None:
    """The planned print of the plate that it has now. The other plate opens again."""
    if survivor.outside_plan:
        return

    run_id = next(
        (
            one.run_id
            for one in (kept, not_kept)
            if one.run_id is not None and one.attempt.plate_id == survivor.plate_id
        ),
        None,
    )

    if run_id is not None:
        matching.link_run(session, survivor, run_id)


def _spools_of(session: Session, record: _Record) -> list[tuple[UUID, int | None]]:
    """The spools that a record surely used: named in its form, or in a slot of it."""
    named = [
        (line.spool_id, line.channel)
        for line in (record.form.lines if record.form else None) or ()
        if line.spool_id is not None
    ]
    in_slots = [
        (one.spool_id, one.channel)
        for one in spools.spools_of_print(session, record.attempt.id)
        if one.spool_id is not None
    ]

    return [*named, *in_slots]


def _propose(
    session: Session,
    survivor: Attempt,
    kept: _Record,
    spools_of_other: Sequence[tuple[UUID, int | None]],
) -> None:
    """The saved result stands in the form and counts nothing. A spool that only the other record
    used gets an open line."""
    form = kept.form or WaitingForm(result=None)
    own = {spool_id for spool_id, _ in _spools_of(session, replace(kept, attempt=survivor))}
    others = [one for one in spools_of_other if one[0] not in own]

    if form.result is None and not form.lines and not others:
        return

    on_plate = {row.revision_id for row in contents_of(session, survivor.id)}
    keep_form(
        survivor,
        replace(
            form,
            contents=tuple(one for one in form.contents if one.revision_id in on_plate),
            lines=with_open_lines(form.lines or (), others) or None,
            before_the_end=_was_before_the_end(survivor, form),
            seen=None,
        ),
        WaitingBecause.MERGED,
    )
    session.flush()


def _was_before_the_end(survivor: Attempt, form: WaitingForm) -> bool:
    if form.saved_at is None or not form.lines:
        return False

    # The moment of saving is real time, so on the clock of the recording nobody can compare them.
    if survivor.state == AttemptState.RUNNING:
        return True

    ended_by = survivor.ended_by

    return not survivor.simulated and ended_by is not None and form.saved_at < ended_by


# --- History --------------------------------------------------------------------------------------


def _record_merged(
    session: Session,
    actor: Actor,
    survivor: Attempt,
    absorbed: Attempt,
    records: tuple[_Record, _Record],
    went_back: Sequence[tuple[Decimal, LinkedItem]],
) -> UUID:
    subject = subject_of(session, survivor)
    kept, not_kept = records
    reserved = history.reserved_for(session, survivor.planned_run_id)
    returned = Reservations(returned=reserved if went_back else ())
    lost: Wording | None = None

    if not_kept.has_result and not_kept.form is not None:
        lost = history_record_text.not_kept_words(not_kept.form)

    words = history_record_text.prints_merged(
        actor,
        subject,
        (kept.times, not_kept.times),
        to_confirm=kept.form,
        not_kept=lost,
        went_back=went_back,
        reservations=returned,
    )

    return history.log(
        session,
        actor,
        "attempt.merged",
        survivor,
        About(
            subject,
            (*returned.spools, *(spool for _, spool in went_back)),
            (print_item(absorbed), *history.planned_run(session, survivor)),
        ),
        words,
        changes={"merged": change(str(absorbed.id), str(survivor.id))},
        ends_undo=history.changed(
            *history.everything_about(survivor.id),
            *history.everything_about(absorbed.id),
            spools.usage_value(survivor.id),
            spools.usage_value(absorbed.id),
        ),
    )

"""What the owner does with attempts: logging by hand, editing, merging and listing."""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import NO_UNDO, Actor, LinkedItem, Wording
from filamentry.activity.sentences import amount, change
from filamentry.core.clock import local_timezone, utc_now
from filamentry.core.errors import ConflictError, InvalidInputError, NotFoundError
from filamentry.core.signals import Provenance
from filamentry.core.text import visible_text
from filamentry.library import service as library
from filamentry.library.contracts import RevisionRef
from filamentry.printer import (
    completion,
    facts,
    filament_use,
    form_facts,
    history,
    history_record_text,
    history_text,
    matching,
    print_kind,
    print_times,
    service,
    slots_reported,
)
from filamentry.printer.answers import answers_of
from filamentry.printer.contents import replace_contents
from filamentry.printer.contracts import AttemptOrigin, AttemptState, SourceKind
from filamentry.printer.form_lines import draft_lines, places_of_form, quick_lines
from filamentry.printer.history import About
from filamentry.printer.history_reservations import Reservations
from filamentry.printer.history_subject import subject_of
from filamentry.printer.models import Attempt
from filamentry.printer.print_filaments import note_logged
from filamentry.printer.results import outcome_of
from filamentry.printer.saved_form import (
    Confirmation,
    PrintTimes,
    WaitingForm,
    keep_form,
    submitted,
)
from filamentry.spools import service as spools
from filamentry.spools.contracts import SETTLEMENT_NUMBER_FACT, UsageLine


@dataclass(frozen=True)
class NewAttempt:
    """A print logged by hand, optionally linked to a model, plate or revision.

    ``form`` is what the result form says; without one the print waits for confirmation. With
    ``state`` RUNNING its lines only say which spool is in use.
    """

    state: AttemptState
    name: str | None = None
    plate_id: UUID | None = None
    revision_id: UUID | None = None
    copies: int = 1
    printer_id: UUID | None = None
    started_at: datetime | None = None
    ended_at: datetime | None = None
    planned_run_id: UUID | None = None
    notes: str | None = None
    form: Confirmation | None = None
    # History from before the app: kept for the record, never deducted from a spool.
    imported: bool = False
    history_grams: Decimal | None = None
    # Callers recording a running print may be on a slightly different clock.
    allow_running_start_skew: bool = True
    model_id: UUID | None = None
    outside_plan: bool = False
    quick_defaults: bool = False
    basis: str | None = None


# --- Finding one ----------------------------------------------------------------------------------


def present_id(session: Session, attempt_id: UUID) -> UUID:
    """The address of a print that was merged leads to the one it is part of now."""
    attempt = session.get(Attempt, attempt_id)

    while attempt is not None and attempt.merged_into_id is not None:
        attempt = session.get_one(Attempt, attempt.merged_into_id)

    if attempt is None:
        raise NotFoundError("This print does not exist.")

    return attempt.id


def get_attempt(session: Session, attempt_id: UUID, *, lock: bool = False) -> Attempt:
    """For a change of it. Refused for a print that is part of another one now."""
    attempt = session.get(Attempt, attempt_id, with_for_update=lock or None, populate_existing=lock)

    if attempt is None:
        raise NotFoundError("This print does not exist.")

    if attempt.merged_into_id is not None:
        raise ConflictError(
            "This print was merged with another one.",
            code="merged",
            context={"attempt_id": str(present_id(session, attempt_id))},
        )

    return attempt


def for_edit(
    session: Session, attempt_id: UUID, version: int, *, is_removed: bool = False
) -> Attempt:
    """``is_removed``: a removed print is wanted, to put it back. Else it can't be changed."""
    attempt = get_attempt(session, attempt_id, lock=True)

    if (attempt.removed_at is not None) != is_removed:
        raise ConflictError(
            "This print isn't removed." if is_removed else "This print was removed.",
            code="not_removed" if is_removed else "removed",
        )

    attempt.check_version(version)

    return attempt


# --- Logging --------------------------------------------------------------------------------------


def log(session: Session, actor: Actor, new: NewAttempt, request_key: str = "log") -> Attempt:
    """Records a print by hand, with its result in the same step.

    A print that overlaps it is proposed for merging, never merged; when that one is counted
    already, this one isn't until the owner answers.
    """
    _check_new(new)
    plate = None if new.plate_id is None else matching.plate_of(session, new.plate_id)
    revision = None if new.revision_id is None else _revision(session, new.revision_id)
    model_id = plate.model_id if plate else None if revision is None else revision.model_id
    if new.model_id is not None and model_id is not None and new.model_id != model_id:
        raise InvalidInputError("Choose a plate or part of this model.", code="other_model")

    model = None
    if model_id is None and new.model_id is not None:
        model = library.model_context(session, new.model_id)

    attempt = _new_record(session, new, model_id or new.model_id)
    attempt.label = (
        visible_text(new.name)
        or (visible_text(plate.name) if plate else None)
        or (None if revision is None else revision.part_name or revision.model_name)
        or (model.name if model else None)
        or f"Print · logged {utc_now().astimezone(local_timezone()):%H:%M}"
    )
    # Asked before the print is stored, or the plan would count it already.
    planned_run_id = new.planned_run_id or matching.planned_run_for(session, attempt, new.plate_id)
    session.add(attempt)
    session.flush()
    note_logged(session, attempt)
    same_ids = filament_use.hold_same_prints(session, attempt)

    if plate is not None or planned_run_id is not None or new.form is not None:
        # Before the first report, which can lock some spools: planned runs go before those, and
        # linking the plate locks every spool.
        filament_use.lock_spools(session, planned_run_id)

    filament_use.report(session, attempt)

    if plate is not None:
        matching.apply_match(
            session,
            actor,
            attempt,
            plate_id=plate.plate_id,
            method=matching.BY_OWNER,
            record_event=False,
        )
    elif revision is not None:
        replace_contents(session, attempt, {revision.revision_id: new.copies}, known=True)

    if planned_run_id is not None:
        matching.link_run(session, attempt, planned_run_id)

    if new.basis is not None and new.basis != form_facts.draft_basis(session, attempt):
        # A start records an observed choice. It books no grams and grants no
        # pieces. The run and plate identity have already been checked.
        if (
            new.state is AttemptState.RUNNING
            and new.planned_run_id
            and new.plate_id
            and new.form
            and new.form.lines
        ):
            attempt.plan_changed_at_start = True
        else:
            raise ConflictError(
                "The plate or spools changed. Check the new details.", code="form_changed"
            )

    _save_form(session, actor, attempt, new, request_key)
    filament_use.report_same_prints(session, same_ids)

    if new.imported:
        facts.report(session, attempt)

    _record_logged(session, actor, attempt)

    return attempt


def _check_new(new: NewAttempt) -> None:
    if new.outside_plan and new.planned_run_id is not None:
        raise InvalidInputError("Remove the planned print or link it to the queue.")

    if new.plate_id is not None and new.revision_id is not None:
        raise InvalidInputError("Choose a plate or a part, not both.")

    is_running = new.state is AttemptState.RUNNING

    if new.imported and (is_running or new.planned_run_id is not None):
        raise InvalidInputError("Imported history is finished and belongs to no plan.")

    if new.imported and new.form is not None:
        raise InvalidInputError("Imported history never changes a spool.")

    if new.history_grams is not None and not new.imported:
        raise InvalidInputError("Enter the grams when you confirm the print.")

    if is_running and new.ended_at is not None:
        raise InvalidInputError("A print that is still going on has no end yet.")


def _revision(session: Session, revision_id: UUID) -> RevisionRef:
    revision = library.revision_refs(session, [revision_id]).get(revision_id)

    if revision is None:
        raise InvalidInputError("One of these part versions does not exist.")

    return revision


def _new_record(session: Session, new: NewAttempt, model_id: UUID | None) -> Attempt:
    """With its kind, which it keeps for good, and the times on the clock of that kind."""
    is_demo = print_kind.is_demo_when_logged(session, model_id)
    followed = service.followed_by(session, is_demo=is_demo)
    printer = followed if new.printer_id is None else service.get_printer(session, new.printer_id)

    # History from before the app was printed somewhere, but not on the printer that is on now.
    if new.imported and new.printer_id is None:
        printer = None

    now = print_times.present_for(session, is_demo=is_demo, printer=printer)
    is_running = new.state is AttemptState.RUNNING
    times = PrintTimes(new.started_at or (now if is_running else None), new.ended_at)
    print_times.check(
        times, now, is_running=is_running, allow_running_start_skew=new.allow_running_start_skew
    )

    return Attempt(
        printer_id=None if printer is None else printer.id,
        origin=AttemptOrigin.IMPORTED if new.imported else AttemptOrigin.MANUAL,
        state=new.state,
        simulated=is_demo,
        logged_on_recording_at=_moment_of_recording(session),
        logged_model_id=new.model_id if not (new.plate_id or new.revision_id) else None,
        outside_plan=new.outside_plan,
        started_at=times.started_at,
        ended_after=new.ended_at,
        # Logged without an end, it ended at the latest now.
        ended_by=None if is_running else new.ended_at or (None if new.imported else now),
        elapsed_s=None if is_running else print_times.length_of(times),
        notes=new.notes,
        history_grams=new.history_grams,
        usage_lines=[],
    )


def _moment_of_recording(session: Session) -> datetime | None:
    if service.source_state(session).kind is not SourceKind.DEMO:
        return None

    return slots_reported.demo_moment(session)


def _save_form(
    session: Session, actor: Actor, attempt: Attempt, new: NewAttempt, request_key: str
) -> None:
    form = new.form
    if new.quick_defaults and (form is None or form.lines is None):
        form = form or Confirmation()
        form = replace(form, lines=quick_lines(session, attempt, form.result, is_draft=True))

    if form is None:
        return

    places = places_of_form(session, attempt, is_draft=True)

    if new.state is not AttemptState.RUNNING:
        with submitted(attempt, form) as answer:
            completion.confirm(
                session,
                actor,
                attempt,
                answer,
                request_key,
                record_event=False,
                places=places,
            )
        return

    # "Still printing" only says which spool is in use.
    if form.notes is not None:
        attempt.notes = form.notes if form.notes.strip() else None

    if form.lines:
        lines = _spools_in_use(places.with_open_lines(form.lines))
        keep_form(attempt, WaitingForm(result=None, lines=lines), because=None)
        filament_use.report(session, attempt)


def _spools_in_use(lines: Sequence[UsageLine]) -> tuple[UsageLine, ...]:
    """Without the number on the line of a known spool. "Mark as started" goes by the colours of the
    file, and colour 1 can be in slot 3. ``spools`` looks up which slot a named spool was in, so a
    wrong number would only hide the print from a late swap of the right slot."""
    # Anonymous colours have distinct identities even when every amount is blank.
    # A printer slot number must not be inferred from a slicer colour number.
    seen: set[UUID] = set()
    # Multiple explicit channels on one physical spool are separate accounting keys.
    channels = Counter(line.spool_id for line in lines if line.line_id is not None)
    in_use = []
    for line in lines:
        if line.spool_id is not None:
            if line.spool_id in seen and line.line_id is None:
                continue
            seen.add(line.spool_id)
        in_use.append(
            UsageLine(
                line.spool_id,
                line.channel if line.spool_id is None or channels[line.spool_id] > 1 else None,
                None,
                Provenance.MANUAL,
                line_id=line.line_id or uuid4(),
            )
        )
    return tuple(in_use)


def _record_logged(session: Session, actor: Actor, attempt: Attempt) -> None:
    """One entry for the print, its result, its link and its planned print, given in one form."""
    subject = subject_of(session, attempt)
    planned = history.planned_run(session, attempt)
    changes: dict[str, Any] = {"state": change(None, str(attempt.state))}
    entry_facts: dict[str, Any] = {"origin": str(attempt.origin)}
    ends_undo: dict[str, str] = {}
    undo = NO_UNDO

    if attempt.notes is not None:
        changes["notes"] = change(None, attempt.notes)

    if attempt.elapsed_s is not None:
        changes["elapsed_s"] = change(None, attempt.elapsed_s, "s")

    if attempt.usage_confirmed:
        changes["used"] = change(None, attempt.usage_lines)
        entry_facts[SETTLEMENT_NUMBER_FACT] = attempt.settlement_number
        ends_undo |= history.changed(spools.usage_value(attempt.id))

    if attempt.owner_result is not None:
        entry_facts[history.RESULT_FACT] = outcome_of(attempt).value

    if attempt.state == AttemptState.RUNNING:
        in_use = _known_spools(session, attempt)
        about = About(subject, in_use, planned)
        words = history_text.print_marked_started(actor, subject, attempt.started_at, in_use)
        # Until it has a result.
        undo = history.while_unchanged(history.outcome(attempt.id))
    else:
        reservations = Reservations(kept=history.reserved_for(session, attempt.planned_run_id))
        spools_named = (*reservations.spools, *history.used_spools(session, attempt))
        about = About(subject, spools_named, planned)
        words = history_record_text.print_logged(
            actor,
            subject,
            answers_of(session, attempt),
            _used_in_words(session, attempt),
            reservations,
        )

    history.log(
        session,
        actor,
        "attempt.logged",
        attempt,
        about,
        words,
        changes=changes,
        facts=entry_facts,
        undo=undo,
        ends_undo=ends_undo,
    )


def _used_in_words(session: Session, attempt: Attempt) -> Wording:
    not_counted = history_record_text.why_not_counted(attempt.waiting_because)
    used = history_record_text.used_line(history.used(session, attempt))

    if attempt.history_grams is not None:
        used = f"{amount(attempt.history_grams)}."

    return not_counted or used or "Grams unknown."


def _known_spools(session: Session, attempt: Attempt) -> tuple[LinkedItem, ...]:
    """The spools that it prints from: those the owner named, else the loaded ones that its plate
    needs. Nothing when one of them is unknown."""
    lines = draft_lines(session, attempt)
    spool_ids = [line.stock.spool_id for line in lines if line.stock is not None]

    if len(spool_ids) != len(lines):
        return ()

    items = history.spool_items(session, spool_ids)

    return tuple(items[spool_id] for spool_id in dict.fromkeys(spool_ids))


def listing(*, state: AttemptState | None, printer_id: UUID | None) -> Select[Attempt]:
    query = select(Attempt).where(Attempt.merged_into_id.is_(None), Attempt.removed_at.is_(None))

    if state is not None:
        query = query.where(Attempt.state == state)

    if printer_id is not None:
        query = query.where(Attempt.printer_id == printer_id)

    return query


def page(
    session: Session, query: Select[Attempt], *, limit: int, offset: int
) -> tuple[list[Attempt], int]:
    """Newest first."""
    total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
    newest_first = query.order_by(Attempt.created_at.desc(), Attempt.id.desc())

    return list(session.scalars(newest_first.limit(limit).offset(offset))), total

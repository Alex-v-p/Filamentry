"""Confirming how a print turned out and what it used. Only the owner's confirmation counts.

This is the one place that books filament. Grams are suggested from the plate's estimate, never from
progress, and stay unknown until the owner enters or accepts them.
"""

from collections import Counter
from contextlib import nullcontext
from dataclasses import dataclass, replace
from uuid import UUID

from sqlalchemy import Select, and_, or_, select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import Actor
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, InvalidInputError, Issue, NotFoundError
from filamentry.core.idempotency import run_once
from filamentry.core.quick_contracts import AppliedWeighIn, ApplyWeighIn, ResultPatch, UndoRef
from filamentry.core.quick_contracts import UsageLine as Edit
from filamentry.core.signals import Provenance
from filamentry.library import service as library
from filamentry.printer import (
    alerting,
    facts,
    filament_use,
    history,
    line_origins,
    pieces,
    print_times,
    results,
    same_print,
    start_estimates,
    waiting,
)
from filamentry.printer.answers import answers_of
from filamentry.printer.completion_history import (
    Confirmed,
    record_confirmed,
    words_for_ledger,
)
from filamentry.printer.contents import contents_of
from filamentry.printer.contracts import (
    AttemptOrigin,
    AttemptState,
    OwnerResult,
    WaitingBecause,
)
from filamentry.printer.form_lines import draft_lines, places_of_form
from filamentry.printer.form_places import NOTHING_ASKED, FormPlaces
from filamentry.printer.history_results import Answers
from filamentry.printer.history_subject import subject_of
from filamentry.printer.kept_lines import KeptLines, filled_in, why_it_waits
from filamentry.printer.models import Attempt
from filamentry.printer.photos import attach_photo
from filamentry.printer.print_filaments import note_named, note_replaced
from filamentry.printer.saved_form import (
    Confirmation,
    ContentResult,
    WaitingForm,
    drop_form,
    is_same_form,
    saved_form,
    waiting_form,
)
from filamentry.spools import service as spools
from filamentry.spools.contracts import PrintChanges, Settlement, ShownSpool, UsageLine
from filamentry.spools.history_contracts import UndoOutcome
from filamentry.spools.print_contracts import MeasuredUse, PrintSpool, VoidReason

__all__ = [
    "Confirmation",
    "ContentResult",
    "QuickConfirmation",
    "apply_weigh_in",
    "confirm",
    "to_confirm",
    "undo_measured_use",
]


@dataclass(frozen=True, kw_only=True)
class QuickConfirmation(Confirmation):
    """For print_acts.log/save_result. The untouched request distinguishes clear from omit."""

    request: ResultPatch
    # The HTTP form also accepts new owner-supplied IDs and legacy rows without one.
    prepared_lines: bool = False
    # Only a rolled-back preview collects warnings. Saving always checks consent.
    preview_tokens: list[str] | None = None


def _quick_form(
    session: Session, attempt: Attempt, form: QuickConfirmation, places: FormPlaces
) -> Confirmation:
    request = form.request
    failed = form.result in (OwnerResult.FAILED, OwnerResult.CANCELLED)
    omitted = "lines" not in request.model_fields_set
    if form.prepared_lines and not omitted:
        corrects = form.corrects if form.corrects is not None else attempt.settlement_number
        return replace(form, corrects=corrects)
    if omitted and form.is_only_an_addition:
        return form

    if omitted and attempt.waiting_result and attempt.waiting_because:
        # Keep the existing duplicate/review checks for a form waiting to be booked.
        return form

    if omitted and attempt.usage_confirmed and not failed:
        return form

    waiting_answer = waiting_form(attempt) if request.patch else None
    if omitted and not attempt.usage_confirmed:
        lines = _suggested_usage(session, attempt, form.result, places)
    else:
        lines = spools.usage_lines(
            session,
            attempt.id,
            request,
            failed=failed,
            waiting=waiting_answer.lines if waiting_answer else None,
        )

    corrects = request.corrects if request.corrects is not None else form.corrects
    if request.patch or (failed and omitted):
        corrects = attempt.settlement_number if corrects is None else corrects

    expanded = replace(form, lines=lines, corrects=corrects)
    return filled_in(expanded, waiting_answer) if waiting_answer else expanded


def _suggested_usage(
    session: Session, attempt: Attempt, result: OwnerResult | None, places: FormPlaces
) -> tuple[UsageLine, ...]:
    """The same suggestions as the sheet. Only an explicit Good accepts a plate estimate."""
    lines: list[UsageLine] = []
    drafts = draft_lines(session, attempt, is_draft=places.is_draft)
    estimates = start_estimates.estimates_of(attempt)
    matches = [
        draft.estimate or start_estimates.estimate_on(draft.stock, estimates) for draft in drafts
    ]
    claims = Counter(match.need.channel for match in matches if match is not None)
    for draft, estimate in zip(drafts, matches, strict=True):
        stock = draft.stock
        if stock and stock.material is None and not draft.in_slot and not draft.saved:
            stock = None
        line = draft.saved or UsageLine(
            stock.spool_id if stock else None,
            draft.channel,
            None,
            Provenance.MANUAL,
            from_slot_uncertainty=bool(draft.in_slot and draft.in_slot.from_uncertain_swap),
        )
        if line.grams is None and draft.is_measured:
            line = replace(line, grams=draft.grams, provenance=Provenance.MEASURED)
        elif (
            line.grams is None
            and result is OwnerResult.GOOD
            and (
                (stock is not None and stock.material is not None)
                or (draft.estimate and draft.stock is None)
            )
            and not draft.was_changed
            and estimate is not None
            and claims[estimate.need.channel] == 1
            and estimate.is_current
            and estimate.usage_provenance is not None
        ):
            line = replace(
                line,
                grams=estimate.need.grams,
                provenance=estimate.usage_provenance,
                waste_missing=estimate.waste_missing,
            )
        elif result is not OwnerResult.GOOD and line.provenance not in (
            Provenance.MANUAL,
            Provenance.MEASURED,
        ):
            line = replace(line, grams=None, provenance=Provenance.MANUAL, waste_missing=False)

        # The sheet can ask for more than one unknown spool. One completely blank answer
        # covers them until the owner actually enters separate pending lines.
        if line.line_id is None and line.spool_id is None and line.grams is None and line in lines:
            continue
        lines.append(line)

    return tuple(lines)


def to_confirm(*, include_missing_results: bool = False) -> Select[Attempt]:
    """Keep the stock query separate from requests to review an unanswered result.

    After the owner applies measured grams the print can still need a result, even though
    the spool is free. Only the result list needs to include those prints.
    """
    is_logged_running = and_(
        Attempt.state == AttemptState.RUNNING, Attempt.origin == AttemptOrigin.MANUAL
    )
    pending = or_(
        Attempt.usage_confirmed.is_(False),
        Attempt.settlement_complete.is_(False),
        Attempt.owner_result == OwnerResult.UNKNOWN,
    )
    if include_missing_results:
        pending = or_(pending, Attempt.owner_result.is_(None))

    return select(Attempt).where(
        Attempt.merged_into_id.is_(None),
        Attempt.removed_at.is_(None),
        Attempt.origin != AttemptOrigin.IMPORTED,
        or_(Attempt.state != AttemptState.RUNNING, is_logged_running),
        pending,
    )


def confirm(
    session: Session,
    actor: Actor,
    attempt: Attempt,
    form: Confirmation,
    request_key: str,
    *,
    record_event: bool = True,
    places: FormPlaces | None = None,
) -> Confirmed:
    """Saves result, copies and usage in one transaction, spools and library included.

    The caller holds the attempt's row lock; spools are locked next and models last, as everywhere
    in this module, so two requests never wait for each other in a circle. Confirming the same
    again changes nothing.

    A result about what may be a print that is counted already is kept whole, and books nothing
    (``Confirmed.is_waiting``). ``record_event`` False: the caller writes one entry about several
    prints, from what this returns. ``places``: what the form asked, when that isn't the form
    of the print as it is now.
    """
    # A stock warning can arise after calculating pieces. It must leave the whole form untouched.
    with session.begin_nested() if isinstance(form, QuickConfirmation) else nullcontext():
        return _confirm(
            session, actor, attempt, form, request_key, record_event=record_event, places=places
        )


def _confirm(
    session: Session,
    actor: Actor,
    attempt: Attempt,
    form: Confirmation,
    request_key: str,
    *,
    record_event: bool,
    places: FormPlaces | None,
) -> Confirmed:
    if (
        isinstance(form, QuickConfirmation)
        or not form.is_only_an_addition
        or form.times is not None
    ):
        # Whoever books has every spool until its transaction ends, so two requests about what may
        # be one print come after each other, and the second one sees what the first one did.
        filament_use.lock_spools(session, attempt.planned_run_id)

    before = answers_of(session, attempt)
    # As the form is now, before new times or a result take anything back.
    places = places or places_of_form(session, attempt)
    if isinstance(form, QuickConfirmation):
        form = _quick_form(session, attempt, form, places)
    was_waiting = attempt.waiting_result
    # Those from an earlier save: the owner says nothing about the filament now.
    has_earlier_lines = form.lines is None or places is NOTHING_ASKED
    _refuse_what_cannot_be_saved(session, attempt, form)

    # Capture the owner's choices before filling in omitted and previously saved lines.
    named_without_grams = {
        (line.spool_id, line.channel)
        for line in form.lines or ()
        if line.spool_id is not None
        and line.grams is None
        and not line.from_slot_uncertainty
        and not line.from_slot_history
    }
    if isinstance(form, QuickConfirmation):
        # Neither a suggestion nor an expanded omission is an owner assertion.
        edits = form.request.lines or ()
        keys = {(edit.spool_id, edit.channel) for edit in edits if edit.spool_id is not None}
        ids = {
            edit.line_id
            for edit in edits
            if edit.line_id is not None and {"spool_id", "grams"} & edit.model_fields_set
        }
        named_without_grams.intersection_update(
            (line.spool_id, line.channel)
            for line in form.lines or ()
            if (line.spool_id, line.channel) in keys or line.line_id in ids
        )
    if attempt.usage_confirmed:
        # A definite swap supplies its own blank row. A logged print can echo it
        # without the feeder number (the named spool has since left that slot).
        # When even the swap time is uncertain, explicitly naming its candidate
        # is independent evidence. An omitted candidate is added only below.
        for place in places.in_print:
            if place.spool_id is None or place.slot_kind is None or place.from_uncertain_swap:
                continue
            named_without_grams.discard((place.spool_id, place.channel))
            if results.is_by_hand(attempt):
                named_without_grams.discard((place.spool_id, None))
    kept = KeptLines.of(session, attempt, form)
    has_new_times = form.times is not None and print_times.change(session, attempt, form.times)
    says_how_it_went = not form.is_only_an_addition

    if has_new_times:
        again = _saved_again(session, actor, attempt, form, request_key)
        says_how_it_went = again is not None
        form = again or form
    elif kept is not None and says_how_it_went:
        form = filled_in(form, kept.form)

    if form.lines:
        inferred_slots = False
        # Without a reported slot the first confirmation can be the first evidence
        # of which swap matters. Ask the same question as when the swap is saved last.
        if (
            attempt.origin == AttemptOrigin.OBSERVED
            and not attempt.usage_confirmed
            and not has_earlier_lines
            and places.in_print
            and all(place.slot_kind is None for place in places.in_print)
        ):
            inferred = spools.spools_of_print(session, attempt.id, answers=form.lines)
            if any(
                place.from_uncertain_swap or place.in_slot_from is not None for place in inferred
            ):
                places = replace(places, in_print=inferred)
                inferred_slots = True

        # A whole-print total answers all slots together. Its one pending line already holds
        # each candidate. Extra blank allocations would turn the total into a false minimum.
        whole_print = isinstance(form, QuickConfirmation) and all(
            line.spool_id is None and line.channel is None and line.grams != 0
            for line in form.lines
        )
        if not whole_print:
            filled = _fill_usage(places, form.lines, inferred_slots=inferred_slots)
            form = replace(form, lines=filled)

        if form.lines and not has_earlier_lines:
            note_replaced(session, attempt, places.replaced(form.lines))
            note_named(session, attempt, places.named_first(form.lines))

    if places.is_draft and form.lines and filament_use.counted_now(attempt):
        # This is the one moment that can create a logging-time debit. Keep
        # its placement with that line through a delayed booking or a correction.
        form = replace(
            form,
            lines=tuple(
                replace(line, counted_at_log=True)
                if line.grams is not None
                and line.after_weigh_in_g is None
                and not line.part_after_unknown
                else line
                for line in form.lines
            ),
        )

    if form.name is not None:
        from filamentry.core.text import visible_text

        name = visible_text(form.name)
        if not results.is_by_hand(attempt) or not name:
            raise InvalidInputError("Enter a name for a print you logged.")
        attempt.label = name

    if form.notes is not None:
        # Only spaces is no note.
        attempt.notes = form.notes if form.notes.strip() else None

    if form.photo is not None:
        attach_photo(session, attempt, form.photo)

    if form.elapsed_s is not None:
        attempt.elapsed_s = form.elapsed_s

    if not says_how_it_went:
        filament_use.report(session, attempt)
        only_added = Confirmed(
            before,
            answers_of(session, attempt),
            says_how_it_went=False,
            has_new_times=has_new_times,
        )

        return _noted(session, actor, attempt, only_added, record_event=record_event)

    result = pieces.result_of(session, attempt, form)

    if (
        isinstance(form, QuickConfirmation)
        and form.lines
        and result in (OwnerResult.FAILED, OwnerResult.CANCELLED)
    ):
        # A waiting form or the piece counts can change the outcome after the first draft.
        form = replace(form, lines=spools.without_estimates(form.lines))

    if not results.is_counted(attempt):
        because = why_it_waits(session, attempt, kept)

        if because is not None:
            pieces.check(session, attempt, form.contents)
            _enter(session, attempt, result)
            waiting.keep_waiting(
                session,
                attempt,
                WaitingForm(result, form.contents, form.lines),
                because,
                needs_owner=kept is not None and kept.needs_owner,
            )
            not_counted = Confirmed(
                before,
                answers_of(session, attempt),
                says_how_it_went=True,
                has_new_times=has_new_times,
                is_waiting=True,
                has_other_form=not is_same_form(attempt.waiting_result, was_waiting),
            )

            return _noted(session, actor, attempt, not_counted, record_event=record_event)

    shown = None
    # A time-only edit rebooks the old answers, including the origins of open lines.
    if places is not NOTHING_ASKED and not (has_new_times and has_earlier_lines):
        shown = _shown(places, form.lines or (), named_without_grams)

    if (
        isinstance(form, QuickConfirmation)
        and form.result is None
        and not form.contents
        and "lines" in form.request.model_fields_set
        and not has_new_times
    ):
        changed = _settle(
            session,
            actor,
            attempt,
            form,
            request_key,
            PrintChanges(facts={"filament_only": True}),
            record_event=record_event,
            form_showed=shown,
            has_earlier_lines=has_earlier_lines,
        )
        filament_use.report(session, attempt)
        return Confirmed(
            before, answers_of(session, attempt), says_how_it_went=False, usage_changed=changed
        )

    return _book(
        session,
        actor,
        attempt,
        form,
        result,
        before,
        request_key,
        record_event=record_event,
        has_new_times=has_new_times,
        # Without a form it is an earlier answer that is booked again.
        form_showed=shown,
        has_earlier_lines=has_earlier_lines,
    )


def _shown(
    places: FormPlaces, lines: tuple[UsageLine, ...], named: set[tuple[UUID, int | None]]
) -> tuple[ShownSpool, ...]:
    """Keep the exact line the owner named, even when its slot was inferred afterwards."""
    shown = list(places.shown(lines))
    answers = tuple(line for line in lines if line.spool_id is not None or line.grams is not None)
    gaps = _unanswered_colours(places, answers)
    # The form starts with the original colours in order. With identical gaps the first
    # answer goes to the first colour, so mark the open ones from the end.
    for index in reversed(range(len(places.in_print))):
        place = places.in_print[index]
        if place.spool_id is None:
            unanswered = bool(gaps and gaps[-1] == place)
            if unanswered:
                gaps.pop()
            shown[index] = replace(shown[index], is_answered=not unanswered)

    present = {(place.spool_id, place.channel) for place in shown}
    return (
        *(
            replace(place, named_without_grams=(place.spool_id, place.channel) in named)
            for place in shown
        ),
        *(
            ShownSpool(line.spool_id, None, line.channel, named_without_grams=True)
            for line in lines
            if (line.spool_id, line.channel) in named
            and (line.spool_id, line.channel) not in present
        ),
    )


def _unanswered_colours(places: FormPlaces, lines: tuple[UsageLine, ...]) -> list[PrintSpool]:
    """Match specific answers first, then one unnumbered answer per remaining colour."""
    specific = []
    anonymous = 0
    for line in lines:
        if line.from_slot_uncertainty or line.from_slot_history:
            continue
        if line.spool_id is None and line.channel is None:
            anonymous += 1
        else:
            specific.append(line)
    return places.unanswered(specific)[anonymous:]


def _fill_usage(
    places: FormPlaces, lines: tuple[UsageLine, ...], *, inferred_slots: bool
) -> tuple[UsageLine, ...]:
    """Keep one open line per unanswered colour, including identical unnumbered colours.

    The ledger has already accounted for answers tied to inferred slots. Match the rest
    once, starting with specific answers. A lone unnumbered zero answers just one gap.
    """
    expanded = places.with_open_lines(lines)
    if places.is_draft:
        return expanded

    gaps = _unanswered_colours(places, lines)
    added = []
    for line in expanded[len(lines) :]:
        if line.spool_id is None:
            # The old form keys gaps by slot. Rebuild the original colours below, but
            # retain a saved question whose slot is no longer on the current form.
            if any(
                place.spool_id is None and place.channel == line.channel
                for place in places.in_print
            ):
                continue
        elif inferred_slots and line.grams is None:
            line = replace(line, from_slot_history=True)
        added.append(line)
    return (
        *lines,
        *added,
        *(UsageLine(None, gap.channel, None, Provenance.MANUAL) for gap in gaps),
    )


def _refuse_what_cannot_be_saved(session: Session, attempt: Attempt, form: Confirmation) -> None:
    if attempt.state == AttemptState.RUNNING and not _can_change_while_running(attempt, form):
        raise ConflictError("This print is still running.", code="still_running")

    # Older clients omit the list to leave usage for later. Only a quick form can turn a
    # deliberately blank answer into one open line.
    if form.lines is not None and not form.lines and not isinstance(form, QuickConfirmation):
        issue = Issue(
            code="empty_usage",
            field="lines",
            message="Add a filament line or leave filament for later. Enter 0 g if none was used.",
        )
        raise InvalidInputError(issue.message, code=issue.code, issues=[issue])

    # The question goes first. A print that is counted already can still be corrected.
    if form.is_only_an_addition or results.is_counted(attempt):
        return

    others = same_print.open_questions(session, attempt)

    if others and same_print.must_answer_first(attempt, others):
        raise ConflictError(
            "First say whether this is the same print as another one.",
            code="same_print_open",
            context={"other_attempt_ids": [str(other.id) for other in others]},
        )


def _can_change_while_running(attempt: Attempt, form: Confirmation) -> bool:
    """Only a print that the owner entered as "Still printing": a result says that it ended, and
    its start and note can be changed before that."""
    if not results.is_by_hand(attempt):
        return False

    has_end = form.times is not None and form.times.ended_at is not None

    return form.result is not None or (form.is_only_an_addition and not has_end)


def _saved_again(
    session: Session, actor: Actor, attempt: Attempt, form: Confirmation, request_key: str
) -> Confirmation | None:
    """What has to be saved now that the print has other times. None: only the times.

    Other times count as saving the print again: what it booked goes back first, and is booked at
    its new time, or not at all when the times raise the question about a print that is counted.
    """
    kept = saved_form(session, attempt)

    if kept is None or kept.result is None:
        return None if form.is_only_an_addition else form

    again = replace(filled_in(form, kept), times=None, corrects=None)
    if again.lines and kept.lines:
        inherited = {
            (line.line_id, line.spool_id, line.weigh_in_id): (
                line.after_weigh_in_g,
                line.part_after_unknown,
            )
            for line in kept.lines
        }
        again = replace(
            again,
            lines=tuple(
                replace(line, weigh_in_id=None, after_weigh_in_g=None, part_after_unknown=False)
                if line.weigh_in_id is not None
                and inherited.get((line.line_id, line.spool_id, line.weigh_in_id))
                == (line.after_weigh_in_g, line.part_after_unknown)
                and spools.weighing_outside_print(
                    session, line.weigh_in_id, attempt.started_at, attempt.ended_after
                )
                else line
                for line in again.lines
            ),
        )

    if not results.is_counted(attempt):
        return again

    if waiting.has_to_wait(session, attempt):
        take_back(session, actor, attempt, f"times:{request_key}", VoidReason.UNDONE)
    else:
        take_back_usage(session, attempt, f"times:{request_key}", VoidReason.UNDONE)

    return again


def _stop_counting(session: Session, actor: Actor, attempt: Attempt) -> None:
    """Its result isn't saved any more, and the library doesn't count it. The usage was taken back
    before."""
    facts.lock_models(session, [attempt])
    facts.take_back(session, actor, attempt)

    for row in contents_of(session, attempt.id):
        row.good = None
        row.failed = None
        row.fit = None

    attempt.owner_result = None
    attempt.confirmed_at = None
    session.flush()


def take_back(
    session: Session, actor: Actor, attempt: Attempt, request_key: str, because: VoidReason
) -> None:
    """Nothing of this print is booked or counted any more. For a merge, a removal and an undo.

    Requires the locks on the print, its planned run and every spool. Whoever calls it says what
    becomes of the plate, and reports the print again.
    """
    result_before = attempt.owner_result
    take_back_usage(session, attempt, request_key, because)
    _stop_counting(session, actor, attempt)

    # A merge takes no answer back: the form of the merged print asks for it again.
    if because is not VoidReason.MERGED:
        alerting.print_result_undone(session, actor, attempt, result_before=result_before)


def take_back_usage(
    session: Session, attempt: Attempt, request_key: str, because: VoidReason
) -> None:
    if not attempt.usage_confirmed:
        return

    spools.void_usage(session, attempt.id, f"{attempt.id}:{request_key}", because=because)
    attempt.usage_confirmed = False
    attempt.settlement_complete = False
    attempt.settlement_number = None
    attempt.usage_lines = []
    session.flush()


def _enter(session: Session, attempt: Attempt, result: OwnerResult) -> None:
    """A print logged by hand is what the owner says it is; no printer said something else."""
    if not results.is_by_hand(attempt):
        return

    if attempt.state == AttemptState.RUNNING:
        print_times.end_by_owner(session, attempt)

    attempt.state = results.STATE_OF_RESULT[result]


# --- Booking --------------------------------------------------------------------------------------


def _book(
    session: Session,
    actor: Actor,
    attempt: Attempt,
    form: Confirmation,
    result: OwnerResult,
    before: Answers,
    request_key: str,
    *,
    record_event: bool,
    has_new_times: bool,
    form_showed: tuple[ShownSpool, ...] | None,
    has_earlier_lines: bool,
) -> Confirmed:
    ends_undo: dict[str, str] = {}
    _enter(session, attempt, result)

    # Its alerts are handled by a result, not by "Don't know yet": also what the printer reported
    # stays open until the owner says how it went.
    if result is not OwnerResult.UNKNOWN:
        ends_undo |= history.changed(*alerting.print_result_noted(session, actor, attempt))

    was_merged = attempt.waiting_because == WaitingBecause.MERGED
    is_new_result = result != attempt.owner_result or was_merged
    fits_given = facts.fits_given_by(session, attempt)
    new_verdicts = pieces.apply(session, attempt, form, result)
    attempt.owner_result = result
    drop_form(attempt)
    session.flush()
    after = answers_of(session, attempt)
    usage_changed = False

    # Worked out before settling, whose entry needs it too: spools are locked before models.
    for fit_note in new_verdicts:
        ends_undo |= library.values_changed_by_fit(session, fit_note)

    # The first answer is news, also when it agrees with what the printer reported.
    is_first_result = history.last_result(session, attempt.id) is None
    # A change of the times is an entry of its own words, which the ledger doesn't have.
    is_own_entry = record_event and has_new_times

    if form.lines is not None:
        subject = subject_of(session, attempt)
        also = words_for_ledger(actor, attempt, subject, before, after, ends_undo)
        usage_changed = _settle(
            session,
            actor,
            attempt,
            form,
            request_key,
            also,
            record_event=record_event and not is_own_entry,
            form_showed=form_showed,
            has_earlier_lines=has_earlier_lines,
        )
    elif attempt.planned_run_id is not None and not attempt.usage_confirmed:
        spools.await_settlement(session, attempt.planned_run_id, filament_use.times_of(attempt))

    # After the usage, which already has the locks on its spools.
    filament_use.report(session, attempt)

    confirmed = Confirmed(
        before,
        after,
        says_how_it_went=True,
        ends_undo=ends_undo,
        has_new_times=has_new_times,
        usage_changed=usage_changed,
    )
    has_news = before != after or usage_changed or is_first_result or is_new_result or has_new_times

    if not has_news:
        return confirmed

    now = utc_now()
    attempt.confirmed_at = now
    attempt.form_folded_at = None
    attempt.updated_at = now
    facts.lock_models(session, [attempt])
    pieces.record_fits(session, actor, attempt, new_verdicts)
    facts.sync(session, actor, attempt, fits_given)

    # One act of the owner is one entry of this print, and the ledger already wrote it with
    # everything else that changed (``PrintChanges``).
    if record_event and (is_own_entry or not usage_changed):
        record_confirmed(session, actor, attempt, confirmed)

    return confirmed


def _settle(
    session: Session,
    actor: Actor,
    attempt: Attempt,
    form: Confirmation,
    request_key: str,
    also: PrintChanges,
    *,
    record_event: bool,
    form_showed: tuple[ShownSpool, ...] | None,
    has_earlier_lines: bool,
) -> bool:
    """Returns False when the ledger already had this usage. ``has_earlier_lines``: the owner now
    saved something else, such as other times, and its lines are those from before."""
    if attempt.origin == AttemptOrigin.IMPORTED:
        raise InvalidInputError("Imported history never changes a spool.")

    lines = form.lines or ()
    line_origins.check(session, attempt, lines)
    # Without a form it is an earlier answer, and the slots can say something else by now.
    settle = spools.settle_again if form_showed is None else spools.settle_attempt
    settled = settle(
        session,
        actor,
        Settlement(
            attempt_id=attempt.id,
            planned_run_id=attempt.planned_run_id,
            times=filament_use.times_of(attempt),
            lines=start_estimates.with_estimates(session, attempt, lines),
            request_key=f"{attempt.id}:{request_key}",
            corrects=form.corrects,
            simulated=attempt.simulated,
            label=attempt.label,
            also=also,
            record_event=record_event,
            form_showed=form_showed,
            books_again=has_earlier_lines,
            quick=form.request if isinstance(form, QuickConfirmation) else None,
            preview_tokens=form.preview_tokens if isinstance(form, QuickConfirmation) else None,
        ),
    )

    # Copied from the ledger, never from the form, so the two cannot say different things.
    attempt.usage_confirmed = True
    attempt.settlement_complete = settled.complete
    attempt.settlement_number = settled.number
    attempt.usage_lines = [filament_use.stored_line(line) for line in settled.lines]

    return settled.changed


# --- History --------------------------------------------------------------------------------------


def _noted(
    session: Session, actor: Actor, attempt: Attempt, confirmed: Confirmed, *, record_event: bool
) -> Confirmed:
    """Saves what books nothing: a note, new times, or a result that isn't counted."""
    has_news = confirmed.before != confirmed.after or confirmed.has_other_form

    if has_news or confirmed.has_new_times:
        attempt.updated_at = utc_now()

        if record_event:
            record_confirmed(session, actor, attempt, confirmed)

    return confirmed


# --- Applying an earlier weighing ---------------------------------------------------------------


def apply_weigh_in(
    session: Session,
    actor: Actor,
    weigh_in_id: UUID,
    request: ApplyWeighIn,
    request_key: str,
) -> AppliedWeighIn:
    """Apply usage alone. Owns the request key. Never calls result, piece or fit confirmation."""

    def apply() -> AppliedWeighIn:
        attempt = _weighed_attempt(session, request.attempt_id)
        attempt.check_version(request.version)
        filament_use.lock_spools(session, attempt.planned_run_id)
        filament_use.report(session, attempt)
        offer = spools.measured_use(session, weigh_in_id)
        if (
            offer is None
            or offer.attempt_id != attempt.id
            or offer.basis != request.basis
            or attempt.state == AttemptState.RUNNING
            or attempt.waiting_result is not None
        ):
            raise ConflictError(
                "These weighings no longer show what this print used. Check the print.",
                code="print_not_measured",
            )

        lines = _measured_lines(session, attempt, offer)
        settled = spools.settle_attempt(
            session,
            actor,
            Settlement(
                attempt.id,
                attempt.planned_run_id,
                filament_use.times_of(attempt),
                start_estimates.with_estimates(session, attempt, lines),
                f"measured:{attempt.id}:{request_key}",
                corrects=attempt.settlement_number,
                simulated=attempt.simulated,
                label=attempt.label,
                usage_only=True,
                also=PrintChanges(facts={"measured_from": str(weigh_in_id)}),
            ),
        )
        if settled.event_id is None:
            raise ConflictError("These grams were already saved.", code="already_settled")

        attempt.usage_confirmed = True
        filament_use.read_usage_again(session, attempt)
        filament_use.report(session, attempt)
        return AppliedWeighIn(
            used_g=offer.used_g,
            event_id=settled.event_id,
            undo=UndoRef(kind="filament", id=settled.event_id),
        )

    with session.begin_nested():
        return run_once(
            session,
            key=request_key,
            scope=f"weigh-ins.apply:{weigh_in_id}",
            request=request,
            result_type=AppliedWeighIn,
            operation=apply,
        )


def _weighed_attempt(session: Session, attempt_id: UUID) -> Attempt:
    attempt = session.get(Attempt, attempt_id, with_for_update=True, populate_existing=True)
    if (
        attempt is None
        or attempt.merged_into_id is not None
        or attempt.removed_at is not None
        or attempt.origin == AttemptOrigin.IMPORTED
    ):
        raise NotFoundError("This print is no longer available.", code="print_unknown")

    return attempt


def _measured_lines(
    session: Session, attempt: Attempt, offer: MeasuredUse
) -> tuple[UsageLine, ...]:
    if offer.line_id is not None:
        edit = Edit(line_id=offer.line_id, grams=offer.used_g, provenance=Provenance.MEASURED)
        return spools.usage_lines(session, attempt.id, ResultPatch(patch=True, lines=[edit]))

    places = spools.spools_of_print(session, attempt.id)
    channels = {place.channel for place in places if place.spool_id == offer.spool_id}
    channel = channels.pop() if len(channels) == 1 else None
    measured = UsageLine(offer.spool_id, channel, offer.used_g, Provenance.MEASURED)
    others: list[UsageLine] = []
    for place in places:
        if place.spool_id == offer.spool_id:
            continue
        line = UsageLine(
            place.spool_id,
            place.channel,
            None,
            Provenance.MANUAL,
            from_slot_uncertainty=place.from_uncertain_swap,
        )
        # A known spool and channel can recur. Each unknown colour needs its own answer.
        if line.spool_id is None or line not in others:
            others.append(line)

    return (measured, *others)


def undo_measured_use(session: Session, actor: Actor, event_id: UUID) -> UndoOutcome | None:
    """Handle a measurement Undo or redo before normal filament Undo. Leave the weighing alone."""
    entry = activity.get_event(session, event_id)
    undo = True
    while entry.undoes_event_id is not None:
        entry = activity.get_event(session, entry.undoes_event_id)
        undo = not undo

    if "measured_from" not in entry.facts or entry.target_id is None:
        return None

    attempt = _weighed_attempt(session, entry.target_id)
    filament_use.lock_spools(session, attempt.planned_run_id)
    outcome = spools.undo(session, actor, event_id)
    if undo and entry.action == "ledger.consumed":
        attempt.usage_confirmed = False
        attempt.settlement_complete = False
        attempt.settlement_number = None
        attempt.usage_lines = []
    else:
        attempt.usage_confirmed = True
        filament_use.read_usage_again(session, attempt)
    filament_use.report(session, attempt)

    return outcome

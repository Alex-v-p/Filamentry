"""The filament lines of a print: its spools, and the grams that can be filled in for each.

The one place that decides this, for the form, the list "Prints to confirm" and accepting estimates
(D6, "Filament lines"). Percent never becomes grams.
"""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from filamentry.core.plan_port import plan
from filamentry.core.signals import Provenance
from filamentry.imports import service as imports
from filamentry.imports.contracts import EstimateState
from filamentry.library import service as library
from filamentry.printer import filament_use, waiting
from filamentry.printer.contracts import AttemptState, OwnerResult
from filamentry.printer.form_places import FormPlaces
from filamentry.printer.line_origins import left_for_line
from filamentry.printer.models import Attempt, AttemptContentRow
from filamentry.printer.own_slots import slots_id
from filamentry.printer.print_filaments import is_same_filament
from filamentry.printer.result_contracts import (
    EmptyBecause,
    FormLine,
    GramsOrigin,
    SpoolRef,
    WeighingQuestion,
)
from filamentry.printer.results import outcome_of
from filamentry.printer.saved_form import as_usage, saved_form, stored_lines
from filamentry.printer.start_estimates import StartEstimate, estimate_on, estimates_of
from filamentry.spools import service as spools
from filamentry.spools.contracts import ReservationState, SlotKind, SpoolStock, UsageLine
from filamentry.spools.history_contracts import HistoryKind, HistoryLine
from filamentry.spools.print_contracts import Measured, NotMeasured, PrintSpool

# Enough to look back past everything that happened to a spool since a print that still waits.
_LOOK_BACK = 200

_RESERVED = (ReservationState.HELD, ReservationState.AWAITING_SETTLEMENT)


@dataclass(frozen=True)
class DraftLine:
    """One spool of the print, with what the server would book for it. ``stock`` None: unknown."""

    stock: SpoolStock | None
    channel: int | None
    in_slot: PrintSpool | None = None
    was_changed: bool = False
    grams: Decimal | None = None
    provenance: Provenance | None = None
    estimate: StartEstimate | None = None
    empty_because: EmptyBecause | None = None
    # A saved line whose estimate left out the colour-change waste.
    waste_missing: bool = False
    # It has a line that the owner saved, counted or not.
    saved: UsageLine | None = None

    @property
    def is_measured(self) -> bool:
        return self.provenance is Provenance.MEASURED

    def as_usage(self) -> UsageLine | None:
        """None while the owner has to say something."""
        if self.stock is None or self.grams is None or self.provenance is None:
            return None

        return UsageLine(self.stock.spool_id, self.channel, self.grams, self.provenance)


def draft_lines(session: Session, attempt: Attempt, *, is_draft: bool = False) -> list[DraftLine]:
    """The saved lines first, then every other spool of the print. Never empty."""
    lines = _open_form(session, attempt, is_draft=is_draft)[0]
    claims = Counter(line.estimate.need.channel for line in lines if line.estimate)
    return [
        replace(line, estimate=None, grams=None, provenance=None, empty_because=EmptyBecause.NONE)
        if line.estimate
        and claims[line.estimate.need.channel] > 1
        and not line.is_measured
        and (not line.saved or line.saved.grams is None)
        else line
        for line in lines
    ]


def places_of_form(session: Session, attempt: Attempt, *, is_draft: bool = False) -> FormPlaces:
    """What the same form asks, for whoever saves it."""
    return _open_form(session, attempt, is_draft=is_draft)[1]


def _open_form(
    session: Session, attempt: Attempt, *, is_draft: bool
) -> tuple[list[DraftLine], FormPlaces]:
    """``is_draft``: a print that is being logged. Its form has the spool in use, else an unknown
    one."""
    form = saved_form(session, attempt)
    saved = form.lines if form is not None and form.lines else ()
    in_slots = spools.spools_of_print(session, attempt.id)
    # Another spool is no answer for a slot that the printer named.
    names_a_slot = any(one.slot_kind is not None for one in in_slots)
    known_places = tuple(one for one in in_slots if one.spool_id is not None)

    answered: tuple[PrintSpool, ...] = ()

    if is_draft and known_places:
        answered = tuple(one for one in in_slots if one.spool_id is None)
        in_slots = known_places

    places = FormPlaces(in_slots, saved, answered, is_draft)
    named = {line.spool_id for line in saved} | {one.spool_id for one in in_slots}
    known = [spool_id for spool_id in named if spool_id is not None]
    stock = {one.spool_id: one for one in spools.list_stock(session, known)} if known else {}
    measured = spools.measured_by_weighing(session, attempt.id)
    per_slot = Counter((one.slot_kind, one.channel) for one in in_slots)
    without_waste = _booked_without_waste(session, attempt)
    stored = stored_lines(attempt)
    displayed = (
        as_usage(stored, editable=True) if any(row.get("entries") for row in stored) else saved
    )
    lines = [
        _saved_line(
            line,
            stock,
            _place_of(line, in_slots),
            _measured_for(line, saved, measured),
            waste_missing=line.waste_missing or (line.spool_id, line.channel) in without_waste,
        )
        for line in displayed
    ]
    # A running manual form names spools only. It has no saved consumption yet.
    if attempt.state == AttemptState.RUNNING and form and form.result is None:
        lines = [
            _with_estimate(attempt, line) if line.grams is None and not line.was_changed else line
            for line in lines
        ]
    there = {line.spool_id for line in saved}

    # An unknown spool only where no saved line is about it.
    unanswered = places.unanswered(saved)
    others = [
        one
        for one in in_slots
        if (one in unanswered if one.spool_id is None else one.spool_id not in there)
    ]
    open_places = Counter(one.spool_id for one in others)

    lines += [
        _open_line(
            attempt,
            one,
            stock,
            measured.get(one.spool_id) if one.spool_id else None,
            was_changed=bool(saved)
            or (one.slot_kind is not None and per_slot[one.slot_kind, one.channel] > 1),
            is_divided=open_places[one.spool_id] > 1,
        )
        for one in others
    ]

    if is_draft and not saved and attempt.logged_model_id and not attempt.plate_id:
        previous = _last_used(session, attempt)
        if len(previous) == 1:
            available = spools.list_stock(session, previous)
            if (
                available
                and not available[0].retired
                and available[0].simulated == attempt.simulated
            ):
                last = DraftLine(available[0], None, empty_because=EmptyBecause.NONE)
                return [last], FormPlaces((_as_place(last),), is_draft=True)

    if not saved and (
        (is_draft and (attempt.planned_run_id or attempt.plate_id))
        or (lines and not names_a_slot and all(line.stock is None for line in lines))
    ):
        # Nobody knows a slot: the plan and the plate can still say which spools it must be.
        planned = _planned_spools(session, attempt) if is_draft else {}
        found = _loaded_for_plate(session, attempt, planned, suggest=is_draft)

        if found:
            return found, FormPlaces(tuple(map(_as_place, found)), is_draft=is_draft)

    return lines or [DraftLine(None, None, empty_because=EmptyBecause.NONE)], places


def _booked_without_waste(
    session: Session, attempt: Attempt
) -> set[tuple[UUID | None, int | None]]:
    """The booked lines that keep "colour-change waste left out". The lines that the print itself
    keeps don't say it."""
    if not attempt.usage_confirmed:
        return set()

    booked = spools.attempt_usage(session, attempt.id).lines

    return {(line.spool_id, line.channel) for line in booked if line.waste_missing}


def _as_place(line: DraftLine) -> PrintSpool:
    """A spool that is guessed from the plate comes from a slot too, so leaving it out is no answer
    about it."""
    if line.stock is None:
        return PrintSpool(None, None, line.channel, None, None)

    kind = SlotKind.EXTERNAL if line.channel is None else SlotKind.FEEDER

    return PrintSpool(line.stock.spool_id, kind, line.channel, None, None)


def _place_of(line: UsageLine, in_slots: Sequence[PrintSpool]) -> PrintSpool | None:
    return next((one for one in in_slots if one.spool_id == line.spool_id is not None), None)


def _measured_for(
    line: UsageLine, saved: Sequence[UsageLine], measured: Mapping[UUID, Measured | NotMeasured]
) -> Decimal | None:
    """A weighing measures the whole spool, and other lines can have grams of it already."""
    of_spool = None if line.spool_id is None else measured.get(line.spool_id)

    return left_for_line(of_spool.used_g, line, saved) if isinstance(of_spool, Measured) else None


def _saved_line(
    line: UsageLine,
    stock: Mapping[UUID, SpoolStock],
    place: PrintSpool | None,
    measured_g: Decimal | None,
    *,
    waste_missing: bool,
) -> DraftLine:
    """With the saved grams as they are. An open one gets what a weighing says since."""
    grams, provenance = line.grams, line.provenance

    if grams is None and measured_g is not None:
        grams, provenance = measured_g, Provenance.MEASURED

    return DraftLine(
        stock=None if line.spool_id is None else stock.get(line.spool_id),
        channel=line.channel,
        in_slot=place,
        was_changed=place is not None and bool(place.in_slot_from or place.in_slot_until),
        grams=grams,
        provenance=None if grams is None else provenance,
        empty_because=EmptyBecause.NONE if grams is None else None,
        # A figure that was typed or weighed since is no longer the slicer's (D6).
        waste_missing=waste_missing and provenance is Provenance.SLICER,
        saved=line,
    )


def _open_line(
    attempt: Attempt,
    place: PrintSpool,
    stock: Mapping[UUID, SpoolStock],
    measured: Measured | NotMeasured | None,
    *,
    was_changed: bool,
    is_divided: bool,
) -> DraftLine:
    """``is_divided``: the spool was in more than one slot during the print."""
    spool = None if place.spool_id is None else stock.get(place.spool_id)
    line = DraftLine(
        spool,
        place.channel,
        in_slot=place,
        was_changed=was_changed,
        empty_because=EmptyBecause.NONE,
    )

    # A weighing that measured the print goes before every estimate.
    if isinstance(measured, Measured):
        if is_divided:
            # It measured the lines together, and nobody knows how the grams are divided.
            return line

        return replace(
            line,
            grams=measured.used_g,
            provenance=Provenance.MEASURED,
            empty_because=None,
        )

    if was_changed:
        return replace(line, empty_because=EmptyBecause.CHANGED_DURING_PRINT)

    return _with_estimate(attempt, line)


def _with_estimate(
    attempt: Attempt, line: DraftLine, known: StartEstimate | None = None
) -> DraftLine:
    """The slicer's figure, only when it was current when the print started, and only for a good
    print."""
    known = known or estimate_on(line.stock, estimates_of(attempt))

    if known is None or known.need.grams is None or known.state is None:
        return line

    if known.state is EstimateState.OLD:
        return replace(line, empty_because=EmptyBecause.ESTIMATE_OLD)

    if known.state is EstimateState.NOT_CONFIRMED:
        return replace(line, estimate=known, empty_because=EmptyBecause.NOT_CONFIRMED)

    if not known.is_current:
        return line

    if outcome_of(attempt) is not AttemptState.SUCCEEDED:
        return replace(line, estimate=known, empty_because=EmptyBecause.OTHER_RESULT)

    return replace(
        line,
        grams=known.need.grams,
        provenance=known.usage_provenance,
        estimate=known,
        empty_because=None,
    )


def _planned_spools(session: Session, attempt: Attempt) -> dict[int, UUID]:
    """By the number of the filament in the file: what is reserved for the planned print."""
    run_id = attempt.planned_run_id
    if run_id is None and attempt.plate_id and attempt.outside_plan:
        # A separate copy can use the same spool without claiming the queued run.
        planned = plan().planned_plates(session, [attempt.plate_id]).get(attempt.plate_id, ())
        run_id = next(
            (row.planned_run_id for row in planned if row.is_demo == attempt.simulated), None
        )

    if run_id is None:
        return {}

    return {
        one.line.channel: one.line.spool_id
        for one in spools.reservations_for_runs(session, [run_id])[run_id]
        if one.state in _RESERVED and one.line.channel is not None
    } | plan().chosen_spools(session, run_id)


def _last_used(session: Session, attempt: Attempt) -> list[UUID]:
    model_id = attempt.logged_model_id
    if attempt.plate_id:
        model_id = imports.models_of_plates(session, [attempt.plate_id]).get(attempt.plate_id)
    if not model_id:
        return []
    revisions = library.every_revision_of(session, model_id)
    matching = select(AttemptContentRow.attempt_id).where(
        AttemptContentRow.revision_id.in_(list(revisions))
    )
    recent = session.scalars(
        select(Attempt.usage_lines)
        .where(
            Attempt.id != attempt.id,
            Attempt.usage_confirmed.is_(True),
            Attempt.removed_at.is_(None),
            Attempt.merged_into_id.is_(None),
            Attempt.simulated == attempt.simulated,
            or_(Attempt.logged_model_id == model_id, Attempt.id.in_(matching)),
        )
        .order_by(Attempt.ended_by.desc().nulls_last(), Attempt.id.desc())
    )
    for lines in recent:
        used = [
            UUID(line["spool_id"])
            for line in lines
            if line.get("spool_id") and (line.get("grams") is None or Decimal(line["grams"]) > 0)
        ]
        if used:
            return used
    return []


def _loaded_for_plate(
    session: Session, attempt: Attempt, planned: Mapping[int, UUID], *, suggest: bool = False
) -> list[DraftLine]:
    """Per filament of the plate the spool of ``planned``, else the one loaded spool that it can be,
    else an unknown spool (D6, "Which lines")."""
    estimates = estimates_of(attempt)
    moment = attempt.started_at or attempt.ended_after or attempt.ended_by

    if not estimates or moment is None:
        return []

    slots = slots_id(attempt.printer_id, simulated=attempt.simulated)
    loaded = {
        one.spool_id: one.channel
        for one in spools.slots_at(session, slots, moment)
        if one.spool_id is not None
    }
    wanted = {*loaded, *planned.values()}
    stock = {
        one.spool_id: one
        for one in spools.list_stock(session, None if suggest else list(wanted))
        if one.simulated == attempt.simulated and not one.retired
    }
    lines = []

    # Reserve before suggesting, independently of the order of the colours.
    reserved_stock = set(planned.values())
    assigned: set[UUID] = set()
    recent: list[UUID] | None = None
    for estimate in estimates:
        reserved = planned.get(estimate.need.channel)
        fitting = [
            one
            for spool_id, one in stock.items()
            if spool_id in loaded
            and spool_id not in reserved_stock
            and spool_id not in assigned
            and is_same_filament(one, estimate.need)
        ]

        if reserved in stock:
            fitting = [stock[reserved]]
        elif suggest and len(fitting) != 1:
            if recent is None:
                recent = _last_used(session, attempt)
            matches = [
                one
                for one in stock.values()
                if one.spool_id not in reserved_stock
                and one.spool_id not in assigned
                and is_same_filament(one, estimate.need)
            ]
            previous = [one for one in matches if one.spool_id in recent]
            fitting = previous or matches

        # A physical spool has just one loaded position. Two matching needs
        # keep their own figures even when only one can name that spool.
        if len(fitting) == 1 and fitting[0].spool_id not in assigned:
            [only] = fitting
            assigned.add(only.spool_id)
            line = DraftLine(only, loaded.get(only.spool_id), empty_because=EmptyBecause.NONE)
            lines.append(
                _with_estimate(
                    attempt, line, estimate if is_same_filament(only, estimate.need) else None
                )
            )
        else:
            good = estimate.is_current and outcome_of(attempt) is AttemptState.SUCCEEDED
            lines.append(
                DraftLine(
                    None,
                    None,
                    estimate=estimate,
                    grams=estimate.need.grams if good else None,
                    provenance=estimate.usage_provenance if good else None,
                    empty_because=EmptyBecause.NONE,
                )
            )

    return lines


# --- In short, for the lists of prints -----------------------------------------------------------


@dataclass(frozen=True)
class SuggestedLine:
    """``suggested_g`` is filled only for a finished print; a failed one used an unknown part."""

    channel: int | None
    spool_id: UUID | None
    estimate_g: Decimal | None
    suggested_g: Decimal | None
    provenance: Provenance | None
    # The plate changed since it was sliced: the grams may no longer be right.
    estimate_stale: bool


def suggestion(session: Session, attempt: Attempt) -> list[SuggestedLine]:
    return [
        SuggestedLine(
            channel=line.channel,
            spool_id=None if line.stock is None else line.stock.spool_id,
            estimate_g=None if line.estimate is None else line.estimate.need.grams,
            suggested_g=line.grams,
            provenance=line.provenance,
            estimate_stale=line.estimate is not None and line.estimate.state is EstimateState.OLD,
        )
        for line in draft_lines(session, attempt)
        # "Unknown spool" alone suggests nothing.
        if line.stock is not None or line.estimate is not None
    ]


# --- For the page ---------------------------------------------------------------------------------


def as_form_lines(
    session: Session, attempt: Attempt, lines: Sequence[DraftLine], *, is_draft: bool = False
) -> list[FormLine]:
    questions = questions_about(session, attempt, lines, is_draft=is_draft)

    return [
        FormLine(
            spool=None if line.stock is None else spool_ref(line.stock),
            channel=line.channel,
            in_slot_from=line.in_slot.in_slot_from if line.in_slot else None,
            in_slot_until=line.in_slot.in_slot_until if line.in_slot else None,
            before_g=None if line.stock is None else _before(session, attempt, line.stock),
            suggested_g=line.grams,
            estimate_g=_estimate_of(line),
            origin=_origin_of(line),
            provenance=line.provenance
            or (line.estimate.usage_provenance if line.estimate else None),
            line_id=getattr(line.saved, "line_id", None),
            shape_not_checked=line.estimate is not None
            and line.estimate.state is EstimateState.NOT_CONFIRMED,
            waste_missing=line.waste_missing
            or (line.estimate is not None and line.estimate.waste_missing),
            empty_because=line.empty_because,
            together_estimate_g=_together(attempt, line, lines),
            question=_question_for(line, questions),
        )
        for line in lines
    ]


def spool_ref(stock: SpoolStock) -> SpoolRef:
    return SpoolRef(
        spool_id=stock.spool_id,
        label=stock.label,
        code=stock.code,
        material=stock.material,
        colour_name=stock.colour_name,
        colour_hex=stock.colour_hex,
    )


def _estimate_of(line: DraftLine) -> Decimal | None:
    if line.estimate is None or not line.estimate.is_current:
        return None

    return line.estimate.need.grams


def _origin_of(line: DraftLine) -> GramsOrigin | None:
    if line.grams is None:
        return None

    if line.is_measured:
        return GramsOrigin.MEASURED

    # Origin answers who supplied the figure. Provenance separately describes
    # what the ledger can conclude about actual usage.
    origin = line.estimate.provenance if line.estimate else line.provenance
    return GramsOrigin.TYPED if origin is Provenance.MANUAL else GramsOrigin.SLICER


def _together(attempt: Attempt, line: DraftLine, lines: Sequence[DraftLine]) -> Decimal | None:
    """ "The slicer's 21.54 g is for both together": of a slot that was changed."""
    if not line.was_changed:
        return None

    of_slot = [one for one in lines if one.was_changed and one.channel == line.channel]
    known = [
        found
        for one in of_slot
        if (found := estimate_on(one.stock, estimates_of(attempt))) is not None and found.is_current
    ]

    return known[0].need.grams if known else None


def _question_for(
    line: DraftLine, questions: Mapping[UUID, WeighingQuestion]
) -> WeighingQuestion | None:
    question = questions.get(line.stock.spool_id) if line.stock else None
    saved = line.saved
    if question and saved:
        return question.model_copy(update={"counted_after": saved.counted_at_log})
    return question


def questions_about(
    session: Session, attempt: Attempt, lines: Sequence[DraftLine], *, is_draft: bool = False
) -> dict[UUID, WeighingQuestion]:
    """Per spool that was weighed before the end of the print, or maybe."""
    usage = [
        UsageLine(line.stock.spool_id, line.channel, None, Provenance.MANUAL)
        for line in lines
        if line.stock is not None
    ]
    found = {}

    for spool_id, moment in waiting.weighed_during(session, attempt, usage).items():
        weighing = next(
            (
                one
                for one in _history(session, spool_id)
                if one.happened_at == moment.weighed_at and one.kind in _AMOUNTS
            ),
            None,
        )
        found[spool_id] = WeighingQuestion(
            counted_after=is_draft and filament_use.counted_now(attempt),
            weigh_in_id=moment.weigh_in_id,
            weighed_at=moment.weighed_at,
            effective_weighed_at=moment.effective_weighed_at,
            net_g=None if weighing is None else weighing.left_g,
            seen_running=_was_seen_running(attempt, moment.effective_weighed_at),
            first_part_g=spools.used_before_weighing(session, attempt.id, spool_id),
        )

    return found


_AMOUNTS = (
    HistoryKind.FIRST_AMOUNT,
    HistoryKind.WEIGHED,
    HistoryKind.ROUGH_AMOUNT,
    HistoryKind.NUMBER_WAS_WRONG,
)


def _was_seen_running(attempt: Attempt, moment: datetime) -> bool:
    """The printer still reported it then, so there is no doubt that the print wasn't done."""
    return (
        attempt.observed_job_id is not None
        and attempt.ended_after is not None
        and moment < attempt.ended_after
    )


def _history(session: Session, spool_id: UUID) -> list[HistoryLine]:
    lines, _ = spools.spool_history(session, spool_id, limit=_LOOK_BACK, offset=0)

    return lines


def _before(session: Session, attempt: Attempt, stock: SpoolStock) -> Decimal | None:
    """What was on the spool when the print started, from what is confirmed so far."""
    newest_first = [
        line
        for line in _history(session, stock.spool_id)
        if line.kind is not HistoryKind.PRINT_OPEN
    ]
    own = [
        place
        for place, line in enumerate(newest_first)
        if line.attempt_id == attempt.id and line.kind is HistoryKind.PRINT
    ]

    if own:
        older = newest_first[own[-1] + 1 :]

        return older[0].left_g if older else None

    started_at = attempt.started_at or attempt.ended_after

    # The weighings of a sample spool show real times, which say nothing on the recording's clock.
    if started_at is None or attempt.simulated:
        return stock.net_g

    before = (
        line
        for line in newest_first
        if line.happened_at is not None and line.happened_at <= started_at
    )

    return next((line.left_g for line in before), None)


def quick_lines(
    session: Session, attempt: Attempt, result: OwnerResult | None, *, is_draft: bool = False
) -> tuple[UsageLine, ...]:
    """The same suggestions as the sheet. A reservation is never a consumption figure."""
    lines = draft_lines(session, attempt, is_draft=is_draft)
    questions = questions_about(session, attempt, lines, is_draft=is_draft)
    selected: list[UsageLine] = []

    for line in lines:
        spool_id = line.stock.spool_id if line.stock else None
        grams = None
        source = Provenance.MANUAL
        if result is not None:
            if line.is_measured or (line.saved and line.saved.provenance is Provenance.MANUAL):
                grams = line.grams
                source = line.provenance or source
            if grams is None and result is OwnerResult.GOOD and line.estimate:
                grams = _estimate_of(line)
                source = line.estimate.usage_provenance or source
        question = _question_for(line, questions)
        selected.append(
            UsageLine(
                spool_id,
                line.channel,
                grams,
                source,
                weigh_in_id=line.saved.weigh_in_id if line.saved else None,
                counted_at_log=bool(line.saved and line.saved.counted_at_log),
                after_weigh_in_g=line.saved.after_weigh_in_g if line.saved else None,
                part_after_unknown=(
                    line.saved.part_after_unknown
                    if line.saved
                    else question is not None and not question.counted_after
                ),
            )
        )

    return tuple(selected)

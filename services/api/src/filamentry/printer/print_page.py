"""One print: how its start and end are known, what was in the slots then, and what it cost."""

from collections.abc import Mapping, Sequence
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.core.plan_port import plan
from filamentry.core.plan_schemas import PlannedPrintOut, PlansOfPrintOut
from filamentry.core.quick_contracts import UndoRef
from filamentry.core.signals import SignalState
from filamentry.library import service as library
from filamentry.printer import attempts, history, print_times, removing, views
from filamentry.printer.contents import contents_of
from filamentry.printer.contracts import AttemptState, PrinterStatus, StartKnown
from filamentry.printer.fact_schemas import (
    CostLine,
    PictureOfPrint,
    PrintPage,
    RemovalPreview,
    ReturnedGrams,
    SlotAtStart,
    UnchangedSpool,
)
from filamentry.printer.form_facts import end_view
from filamentry.printer.form_lines import as_form_lines, draft_lines, spool_ref
from filamentry.printer.models import Attempt, Job, Printer, UndoStep
from filamentry.printer.own_slots import OWN_CHANNELS, slots_id
from filamentry.printer.print_list import length_of, model_names_of
from filamentry.printer.result_contracts import FormLine, GramsOrigin, SpoolRef
from filamentry.printer.results import is_by_hand
from filamentry.printer.saved_form import as_usage
from filamentry.printer.undo_steps import UndoKind, left_behind
from filamentry.spools import service as spools
from filamentry.spools.contracts import AmountState, SlotContent, SlotKind
from filamentry.spools.history_contracts import HistoryKind

# Far more than one spool ever has.
_ALL = 10_000


def print_page(session: Session, attempt_id: UUID) -> PrintPage:
    """A merged print leads to the one it is part of now, and a removed one can still be opened."""
    attempt = attempts.get_attempt(session, attempts.present_id(session, attempt_id))
    # First: it tries the removal and takes it back, which makes the session read everything again.
    removal = _removal(session, attempt)
    [view] = views.attempt_views(session, [attempt])
    if not attempt.removed_at:
        step = session.scalar(
            select(UndoStep)
            .where(
                UndoStep.undone_at.is_(None),
                UndoStep.kind.in_((UndoKind.LOGGED, UndoKind.CONFIRMED, UndoKind.ACCEPTED)),
                UndoStep.after["prints"][str(attempt.id)].is_not(None),
            )
            .order_by(UndoStep.created_at.desc(), UndoStep.id.desc())
            .limit(1)
        )
        if step and step.after["prints"][str(attempt.id)] == left_behind(session, attempt):
            batch = step.kind == UndoKind.ACCEPTED
            view.undo = UndoRef(kind="batch" if batch else "printer", id=step.id)
            view.event_id = step.event_id
    job = session.get(Job, attempt.observed_job_id) if attempt.observed_job_id else None
    lines = as_form_lines(session, attempt, draft_lines(session, attempt))
    length_s, is_minimum = _length_so_far(attempt, job)
    cost_lines = _cost_lines(session, attempt, lines)
    cost, cost_is_minimum, cost_is_estimate = _cost(session, attempt, lines, cost_lines)
    remaining_s, finish_at = _finish(session, attempt)
    model_id, model_name = _model_of(session, attempt)

    return PrintPage(
        attempt=view,
        model_id=model_id,
        model_name=model_name,
        progress_pct=job.last_progress_pct if job else None,
        last_seen_at=job.last_seen_at if job and attempt.state == AttemptState.RUNNING else None,
        start_is=None if attempt.start_is is None else StartKnown(attempt.start_is),
        started_after=attempt.started_after,
        end=end_view(attempt),
        duration_s=length_s,
        duration_is_minimum=is_minimum,
        remaining_s=remaining_s,
        finish_at=finish_at,
        slots_at_start=_print_slots(session, attempt, lines),
        cost_lines=cost_lines,
        cost=None if cost is None else str(spools.in_cents(cost)),
        cost_exact=cost,
        cost_is_minimum=cost_is_minimum,
        cost_is_estimate=cost_is_estimate,
        picture=_picture(attempt, has_model=model_id is not None),
        planned=_planned(session, attempt),
        plans=PlansOfPrintOut.model_validate(
            plan().plans_of_print(
                session,
                started_at=attempt.started_at,
                ended_at=attempt.ended_by,
                recorded_at=attempt.created_at,
                is_demo=attempt.simulated,
            )
        ),
        removal=removal,
    )


def _planned(session: Session, attempt: Attempt) -> PlannedPrintOut | None:
    if attempt.planned_run_id is None:
        return None

    found = plan().planned_runs(session, [attempt.planned_run_id]).get(attempt.planned_run_id)

    return None if found is None else PlannedPrintOut.model_validate(found)


def _finish(session: Session, attempt: Attempt) -> tuple[int | None, datetime | None]:
    """The time left and "done about", only as long as the printer says both now."""
    if attempt.state != AttemptState.RUNNING or attempt.printer_id is None:
        return None, None

    printer = views.printer_view(session, session.get_one(Printer, attempt.printer_id))
    is_printing = (
        printer.active_attempt_id == attempt.id
        and printer.status.state is SignalState.FRESH
        and printer.status.value is PrinterStatus.PRINTING
        and printer.remaining_s.state is SignalState.FRESH
    )

    if not is_printing:
        return None, None

    return printer.remaining_s.value, printer.printer_eta_at


def _length_so_far(attempt: Attempt, job: Job | None) -> tuple[int | None, bool]:
    if attempt.state != AttemptState.RUNNING or job is None or attempt.started_at is None:
        return length_of(attempt)

    # As far as it was seen. During a gap nobody knows whether it goes on.
    return int((job.last_seen_at - attempt.started_at).total_seconds()), True


def _model_of(session: Session, attempt: Attempt) -> tuple[UUID | None, str | None]:
    contents = contents_of(session, attempt.id)
    refs = library.revision_refs(session, [one.revision_id for one in contents])

    for ref in refs.values():
        return ref.model_id, ref.model_name

    if attempt.plate_id is not None:
        found = model_names_of(session, [attempt.plate_id]).get(attempt.plate_id)

        if found is not None:
            return found

    if not contents and attempt.logged_model_id is not None:
        models = library.model_summaries(session, [attempt.logged_model_id])
        if models:
            return attempt.logged_model_id, next(iter(models)).name

    return None, contents[0].model_name if contents else None


def _picture(attempt: Attempt, *, has_model: bool) -> PictureOfPrint:
    if attempt.photo_file_id is not None:
        return PictureOfPrint.PHOTO

    if attempt.kept_picture_name is not None:
        return PictureOfPrint.CAMERA

    return PictureOfPrint.MODEL if has_model else PictureOfPrint.NONE


# --- Cost -----------------------------------------------------------------------------------------


def _cost_lines(session: Session, attempt: Attempt, lines: Sequence[FormLine]) -> list[CostLine]:
    """Per filament: what is booked, else what the form would fill in."""
    if attempt.usage_confirmed:
        booked = spools.attempt_usage(session, attempt.id).lines
        named = [line.spool_id for line in booked if line.spool_id is not None]
        refs = _spool_refs(session, named)
        found = []

        for line in booked:
            used = spools.line_use(line, *_price_of(session, line.spool_id))
            found.append(
                CostLine(
                    spool=None if line.spool_id is None else refs.get(line.spool_id),
                    channel=line.channel,
                    grams=used.grams,
                    cost=used.cost,
                    is_minimum=used.is_minimum,
                )
            )

        return found

    if attempt.state == AttemptState.RUNNING or attempt.waiting_because is not None:
        return []

    return [
        CostLine(
            spool=line.spool,
            channel=line.channel,
            grams=line.suggested_g,
            cost=spools.filament_cost(
                *_price_of(session, None if line.spool is None else line.spool.spool_id),
                line.suggested_g,
            ),
            is_minimum=False,
        )
        for line in lines
    ]


def _price_of(session: Session, spool_id: UUID | None) -> tuple[Decimal | None, Decimal | None]:
    """The price of a spool and the grams it is for."""
    if spool_id is None:
        return None, None

    bought = spools.get_spool(session, spool_id).description

    return bought.price, bought.bought_net_g


def _cost(
    session: Session, attempt: Attempt, lines: Sequence[FormLine], cost_lines: Sequence[CostLine]
) -> tuple[Decimal | None, bool, bool]:
    """The cost, whether that is "at least", and whether it comes from the estimate."""
    if attempt.usage_confirmed:
        booked = spools.attempt_costs(session, [attempt.id], exact=True).get(attempt.id)

        if booked is None:
            return None, False, False

        return booked.known_cost, booked.is_minimum, False

    known = [line.cost for line in cost_lines if line.cost is not None]

    # An estimate that misses a colour or a price is no estimate of the whole print.
    if not known or len(known) != len(cost_lines):
        return None, False, False

    is_estimate = any(line.origin is not GramsOrigin.MEASURED for line in lines)

    return sum(known, Decimal(0)), False, is_estimate


def _spool_refs(session: Session, spool_ids: Sequence[UUID]) -> dict[UUID, SpoolRef]:
    if not spool_ids:
        return {}

    return {one.spool_id: spool_ref(one) for one in spools.list_stock(session, list(spool_ids))}


# --- Removing -------------------------------------------------------------------------------------


def _removal(session: Session, attempt: Attempt) -> RemovalPreview | None:
    if not is_by_hand(attempt) or attempt.removed_at is not None:
        return None

    went_back = {item.id: grams for grams, item in removing.went_back_on(session, attempt)}
    named = []

    if attempt.usage_confirmed:
        lines = as_usage(attempt.usage_lines)
        named = list(dict.fromkeys(line.spool_id for line in lines if line.spool_id is not None))

    stock = {one.spool_id: one for one in spools.list_stock(session, named)} if named else {}
    plates = history.run_items(session, attempt.planned_run_id)

    return RemovalPreview(
        returned=[
            ReturnedGrams(spool=spool_ref(stock[spool_id]), grams=went_back[spool_id])
            for spool_id in named
            if spool_id in went_back
        ],
        unchanged=[
            UnchangedSpool(spool=spool_ref(stock[spool_id]), net_g=stock[spool_id].net_g)
            for spool_id in named
            if spool_id not in went_back
        ],
        opens_plate=attempt.planned_run_id is not None,
        plate_name=next((plate.name for plate in plates), None),
    )


# --- The slots of this print ---------------------------------------------------------------------


def _print_slots(
    session: Session, attempt: Attempt, lines: Sequence[FormLine]
) -> list[SlotAtStart]:
    """Slots on the print's own printer, now while it runs and at the start otherwise."""
    printer = None if attempt.printer_id is None else session.get(Printer, attempt.printer_id)
    running = attempt.state == AttemptState.RUNNING and attempt.removed_at is None
    at = (
        print_times.present_for(session, is_demo=attempt.simulated, printer=printer)
        if running
        else attempt.started_at
    )

    if at is None:
        return []

    slots_there = slots_id(attempt.printer_id, simulated=attempt.simulated)
    loaded = {
        one.channel: one
        for one in spools.slots_at(session, slots_there, at)
        if one.slot_kind is SlotKind.FEEDER and one.channel is not None
    }
    signals = {} if printer is None else printer.signals
    reported = (signals.get("channels") or {}).get("value") or ()
    always_there = () if attempt.simulated else OWN_CHANNELS
    channels = sorted({*loaded, *always_there, *(one["channel"] for one in reported)})
    spool_ids = [one.spool_id for one in loaded.values() if one.spool_id is not None]
    stock = {one.spool_id: one for one in spools.list_stock(session, spool_ids)}
    before = {
        line.spool.spool_id: line.before_g for line in lines if line.spool and not line.in_slot_from
    }
    slots = []

    for channel in channels:
        slot = loaded.get(channel)

        if slot is None:
            slots.append(SlotAtStart(channel=channel, content=SlotContent.UNKNOWN))
        elif slot.spool_id is None or slot.spool_id not in stock:
            slots.append(
                SlotAtStart(channel=channel, content=SlotContent.EMPTY, set_at=slot.loaded_from)
            )
        else:
            spool = stock[slot.spool_id]
            if running:
                # The slot response has no field for the certainty of a current amount.
                net_g = spool.net_g if spool.amount_state == AmountState.MEASURED else None
            else:
                net_g = _grams_then(session, attempt, spool.spool_id, before)

            slots.append(
                SlotAtStart(
                    channel=channel,
                    content=SlotContent.SPOOL,
                    spool=spool_ref(spool),
                    net_g=net_g,
                    set_at=slot.loaded_from,
                )
            )

    return slots


def _grams_then(
    session: Session, attempt: Attempt, spool_id: UUID, before: Mapping[UUID, Decimal | None]
) -> Decimal | None:
    """From what is confirmed so far. The print's own spools have it in the form already."""
    if spool_id in before:
        return before[spool_id]

    # The weighings of a sample spool have real times, which say nothing on the recording's clock.
    if attempt.simulated or attempt.started_at is None:
        return None

    newest_first, _ = spools.spool_history(session, spool_id, limit=_ALL, offset=0)

    for line in newest_first:
        is_booked = line.kind is not HistoryKind.PRINT_OPEN

        if is_booked and line.happened_at and line.happened_at <= attempt.started_at:
            return line.left_g

    return None

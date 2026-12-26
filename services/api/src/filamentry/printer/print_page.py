"""One print: how its start and end are known, what was in the slots then, and what it cost."""

from collections.abc import Mapping, Sequence
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.library import service as library
from filamentry.printer import attempts, views
from filamentry.printer.contents import contents_of
from filamentry.printer.contracts import AttemptState, StartKnown
from filamentry.printer.fact_schemas import PictureOfPrint, PrintPage, SlotAtStart
from filamentry.printer.form_facts import end_view
from filamentry.printer.form_lines import as_form_lines, draft_lines, spool_ref
from filamentry.printer.models import Attempt, Job, Printer
from filamentry.printer.print_list import length_of, model_names_of
from filamentry.printer.result_contracts import FormLine, GramsOrigin
from filamentry.spools import service as spools
from filamentry.spools.contracts import SlotContent, SlotKind
from filamentry.spools.history_contracts import HistoryKind

_CENT = Decimal("0.01")

# Far more than one spool ever has.
_ALL = 10_000


def print_page(session: Session, attempt_id: UUID) -> PrintPage:
    """A merged print leads to the one it is part of now, and a removed one can still be opened."""
    attempt = attempts.get_attempt(session, attempts.present_id(session, attempt_id))
    [view] = views.attempt_views(session, [attempt])
    job = session.get(Job, attempt.observed_job_id) if attempt.observed_job_id else None
    lines = as_form_lines(session, attempt, draft_lines(session, attempt))
    length_s, is_minimum = _length_so_far(attempt, job)
    cost, cost_is_minimum, cost_is_estimate = _cost(session, attempt, lines)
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
        slots_at_start=_slots_at_start(session, attempt, lines),
        cost=None if cost is None else str(cost),
        cost_is_minimum=cost_is_minimum,
        cost_is_estimate=cost_is_estimate,
        picture=_picture(attempt, has_model=model_id is not None),
    )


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

    return None, contents[0].model_name if contents else None


def _picture(attempt: Attempt, *, has_model: bool) -> PictureOfPrint:
    if attempt.photo_file_id is not None:
        return PictureOfPrint.PHOTO

    if attempt.kept_picture_name is not None:
        return PictureOfPrint.CAMERA

    return PictureOfPrint.MODEL if has_model else PictureOfPrint.NONE


# --- Cost -----------------------------------------------------------------------------------------


def _cost(
    session: Session, attempt: Attempt, lines: Sequence[FormLine]
) -> tuple[Decimal | None, bool, bool]:
    """The cost, whether that is "at least", and whether it comes from the estimate."""
    if attempt.usage_confirmed:
        booked = spools.attempt_costs(session, [attempt.id]).get(attempt.id)

        if booked is None:
            return None, False, False

        return booked.known_cost, booked.is_minimum, False

    if attempt.state == AttemptState.RUNNING or attempt.waiting_because is not None:
        return None, False, False

    estimated = [_cost_of(session, line) for line in lines]
    known = [cost for cost in estimated if cost is not None]

    # An estimate that misses a colour or a price is no estimate of the whole print.
    if not known or len(known) != len(estimated):
        return None, False, False

    is_estimate = any(line.origin is not GramsOrigin.MEASURED for line in lines)

    return sum(known, Decimal(0)).quantize(_CENT, ROUND_HALF_UP), False, is_estimate


def _cost_of(session: Session, line: FormLine) -> Decimal | None:
    """STOPGAP(cost-of-estimate): ``spools`` only prices what is booked."""
    if line.spool is None or line.suggested_g is None:
        return None

    bought = spools.get_spool(session, line.spool.spool_id).description

    if bought.price is None or not bought.bought_net_g:
        return None

    return bought.price * line.suggested_g / bought.bought_net_g


# --- The slots when it started --------------------------------------------------------------------


def _slots_at_start(
    session: Session, attempt: Attempt, lines: Sequence[FormLine]
) -> list[SlotAtStart]:
    """What the owner said was in every slot then. Empty and unknown are not the same."""
    if attempt.printer_id is None or attempt.started_at is None:
        return []

    printer = session.get_one(Printer, attempt.printer_id)
    loaded = {
        one.channel: one
        for one in spools.slots_at(session, printer.id, attempt.started_at)
        if one.slot_kind is SlotKind.FEEDER and one.channel is not None
    }
    reported = (printer.signals.get("channels") or {}).get("value") or ()
    channels = sorted({*loaded, *(one["channel"] for one in reported)})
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
            slots.append(
                SlotAtStart(
                    channel=channel,
                    content=SlotContent.SPOOL,
                    spool=spool_ref(stock[slot.spool_id]),
                    net_g=_grams_then(session, attempt, slot.spool_id, before),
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

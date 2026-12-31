"""What is in the printer that is followed, and colours that don't match (D4, "Slots")."""

from dataclasses import asdict
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import ActivityFilter, Actor
from filamentry.core.errors import ConflictError
from filamentry.core.idempotency import fingerprint
from filamentry.filament.reading import FilamentNow
from filamentry.filament.schemas_slots import (
    ColourAnswerRequest,
    FilamentSlots,
    SlotColourKept,
    SlotOut,
)
from filamentry.filament.slot_colours import is_another_colour, reported_name
from filamentry.printer import service as printer
from filamentry.printer.contracts import ReportedSlots, SourceKind
from filamentry.spools import service as spools
from filamentry.spools.contracts import SlotColourAnswer, SlotKind, SlotState, SlotStates
from filamentry.spools.schemas import AmountOut


def filament_slots(session: Session) -> FilamentSlots:
    now = FilamentNow(session, only_loaded=True)
    reported, places = now.reported, now.places
    answers = {
        (one.slot_kind, one.channel): one.reported_colour
        for one in spools.slot_colour_answers(session, places.printer_id)
    }

    def out(place: SlotState) -> SlotOut:
        colour = reported_colour(reported, place.slot_kind, place.channel)
        spool_id = place.spool_id
        note = None

        if spool_id is not None and is_another_colour(now.details[spool_id].stock, colour):
            is_answered = answers.get((place.slot_kind, place.channel)) == colour
            note = None if is_answered else colour

        return SlotOut(
            slot_kind=place.slot_kind,
            channel=place.channel,
            content=place.content,
            spool=None if spool_id is None else now.ref(spool_id),
            amount=None if spool_id is None else AmountOut.of(now.free[spool_id]),
            since=place.since,
            since_unknown=place.since_unknown,
            in_use=place.slot_kind is SlotKind.FEEDER
            and place.channel is not None
            and place.channel == reported.active_channel,
            colour_note=note,
            is_before_running_print=spool_id is not None and now.is_before_running_print(spool_id),
        )

    return FilamentSlots(
        source=reported.source.kind,
        printer_id=places.printer_id,
        now=reported.changes_now,
        has_unreported_slots=reported.source.has_unreported_slots,
        slots=[out(place) for place in places.slots],
        holder=out(places.holder),
        active_channel=reported.active_channel,
        active_is_fresh=reported.is_fresh,
        active_seen_at=reported.observed_at,
        basis=slot_basis(places),
    )


def slot_basis(places: SlotStates) -> str:
    """Only placement facts affect this token, so watching the printer cannot expire it."""
    return fingerprint(asdict(places))


def reported_colour(reported: ReportedSlots, kind: SlotKind, channel: int | None) -> str | None:
    if kind is not SlotKind.FEEDER:
        return None

    return next(
        (reported_name(slot.colour_name) for slot in reported.slots if slot.channel == channel),
        None,
    )


def keep_spool_in_slot(session: Session, actor: Actor, request: ColourAnswerRequest) -> bool:
    """ "White is right": no note about this colour any more. False when that was said already.

    Refused when the printer reports something else by now, or another spool is in the slot.
    """
    reported = printer.reported_slots(session)
    refuse_other_printer(session, reported, request.printer_id)
    colour = reported_colour(reported, request.slot_kind, request.channel)

    if colour is None or colour != reported_name(request.reported_colour):
        raise ConflictError(
            "The printer reports another colour there by now.", code="reported_colour_changed"
        )

    return spools.keep_slot_spool(
        session,
        actor,
        SlotColourAnswer(
            printer_id=request.printer_id,
            slot_kind=request.slot_kind,
            channel=request.channel,
            spool_id=request.spool_id,
            reported_colour=colour,
        ),
    )


def answer_slot_colour(
    session: Session, actor: Actor, request: ColourAnswerRequest
) -> SlotColourKept:
    """Keeps the answer and gives the slots as they are then, with the entry for Undo."""
    event_id = None

    if keep_spool_in_slot(session, actor, request):
        [entry], _ = activity.list_events(session, ActivityFilter(actions=("slot.kept",)), limit=1)
        event_id = entry.id

    return SlotColourKept(**dict(filament_slots(session)), event_id=event_id)


def refuse_other_printer(session: Session, reported: ReportedSlots, printer_id: UUID) -> None:
    """The page showed other slots than those of the source that is on now.

    "Off" and the own printer have the same ones.
    """
    source = reported.source
    is_there = source.kind is not SourceKind.DEMO or source.printer_id is not None

    if not is_there or printer_id != source.slots_id:
        raise ConflictError(
            "Another printer is followed by now, so these are not its slots.",
            code="printer_changed",
        )

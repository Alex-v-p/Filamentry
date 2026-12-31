"""The last good print of a plate as a source of figures: E6 of docs/design/D3.md."""

from collections.abc import Iterable, Sequence
from dataclasses import replace
from uuid import UUID

from pydantic import TypeAdapter
from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import APP
from filamentry.core.colours import colour_name
from filamentry.core.ids import new_id
from filamentry.core.signals import Provenance
from filamentry.imports import figure_store, shapes
from filamentry.imports.contracts import ChannelRequirement, LastPrint, PlateContent
from filamentry.imports.figure_catch_up import catch_up
from filamentry.imports.figure_events import as_lines, with_every_filament
from filamentry.imports.figures.compare import pair_filaments
from filamentry.imports.figures.events import LastPrintRecorded, PrintSaid
from filamentry.imports.figures.facts import (
    FigureSet,
    Origin,
    Placement,
    PlateFacts,
    PlateFilament,
    PlateObject,
)
from filamentry.imports.models import Estimate, Plate, PlateEvent
from filamentry.imports.values import channel_to_json
from filamentry.library import service as library

_RECORDED = TypeAdapter(LastPrintRecorded)


def record_last_print(session: Session, plate_id: UUID, print_: LastPrint) -> None:
    """E6: a print of this plate was confirmed Good, with its grams and time.

    The same print twice changes nothing; one that was corrected replaces what it said before.
    Its figures only count while nothing else is current.
    """
    plate = session.get(Plate, plate_id)
    file = f"print:{print_.attempt_id}"

    if plate is None or not print_.channels:
        return

    catch_up(session, [plate_id])

    said = _said_by(print_)
    known = _event_of(session, plate_id, file)

    if known is not None:
        if _RECORDED.validate_python(known.payload).said == said:
            return

        figure_store.take_back(session, plate_id, known.task)

    made_for = _plate_at_start(session, plate_id, print_)
    # A filament of the plate that the print doesn't name is unknown, not unused.
    channels = with_every_filament(made_for.filaments or (), print_.channels)
    row = Estimate(
        id=new_id(),
        plate_id=plate_id,
        source=Provenance.HISTORICAL,
        origin=Origin.LAST_PRINT,
        channels=[channel_to_json(one) for one in channels],
        total_grams=None,
        duration_s=print_.duration_s,
        # Everything that left the spool was weighed or entered for that print.
        grams_include_waste=True,
        conflicts=[],
    )
    session.add(row)
    session.flush()
    figures = FigureSet(
        id=str(row.id),
        origin=Origin.LAST_PRINT,
        made_for=made_for,
        is_plate_known=print_.started_at is not None,
        lines=as_lines(channels),
        duration_s=print_.duration_s,
        file=file,
    )
    event = LastPrintRecorded(figures, said)
    figure_store.append(session, APP, plate_id, [event], figure_store.new_task())


def forget_last_print(
    session: Session, attempt_id: UUID, *, keep_plate_id: UUID | None = None
) -> None:
    """The print isn't a good one of its plate after all. An earlier good print counts again."""
    found = [
        event
        for event in session.scalars(_events_of(f"print:{attempt_id}"))
        if event.plate_id != keep_plate_id
    ]
    figure_store.lock_plates(session, [event.plate_id for event in found])

    for event in found:
        figure_store.take_back(session, event.plate_id, event.task)


def _events_of(file: str) -> Select[PlateEvent]:
    return (
        select(PlateEvent)
        .where(
            PlateEvent.kind == LastPrintRecorded.__name__,
            PlateEvent.payload["figures"]["file"].as_string() == file,
            PlateEvent.undone_at.is_(None),
        )
        .order_by(PlateEvent.plate_id)
    )


def _event_of(session: Session, plate_id: UUID, file: str) -> PlateEvent | None:
    return session.scalars(_events_of(file).where(PlateEvent.plate_id == plate_id)).first()


def _said_by(print_: LastPrint) -> PrintSaid:
    contents = print_.contents

    return PrintSaid(
        as_lines(print_.channels),
        print_.duration_s,
        print_.started_at,
        None
        if contents is None
        else tuple(sorted((str(one.revision_id), one.copies) for one in contents)),
    )


def _plate_at_start(session: Session, plate_id: UUID, print_: LastPrint) -> PlateFacts:
    """The plate as it was then, with the filament that was really printed.

    Not known when it started, or what was on the plate: not known here either.
    """
    if print_.started_at is None:
        return PlateFacts()

    facts = figure_store.state_at(session, plate_id, print_.started_at).now().facts
    facts = _with_printed_filaments(facts, print_.channels)

    if print_.contents is None or _holds(facts, print_.contents):
        return facts

    # Another revision or number of copies was printed than the plate had.
    refs = library.revision_refs(session, [one.revision_id for one in print_.contents])
    known = shapes.of_revisions(session, list(refs))
    objects: list[PlateObject] = []

    for one in print_.contents:
        ref = refs.get(one.revision_id)
        found = known.get(one.revision_id)
        current: Iterable[PlateObject] = (
            found.current.shapes if found and found.current else (PlateObject(),)
        )
        objects += [
            replace(
                shape,
                placements=(Placement(one.copies),),
                part=str(ref.part_id) if ref else None,
                revision=str(one.revision_id),
            )
            for shape in current
        ]

    return replace(facts, objects=tuple(objects), content=None)


def _with_printed_filaments(
    facts: PlateFacts, channels: Sequence[ChannelRequirement]
) -> PlateFacts:
    """The spools can differ from the filament of the plate, and the grams are theirs."""
    printed = [
        PlateFilament(one.material, colour_name(one.colour_name, one.colour_hex), one.channel)
        for one in channels
        if one.grams != 0
    ]

    if not any(one.material or one.colour for one in printed):
        return facts

    # The project doesn't name its filament, so there is nothing to hold the spools against.
    if not facts.filaments and facts.has_project:
        return facts

    pairs, only_on_plate, only_printed = pair_filaments(facts.filaments or (), printed)
    found = [_as_printed(on_plate, spool) for on_plate, spool in pairs]

    if not only_printed and found == [on_plate for on_plate, _ in pairs]:
        return facts

    return replace(facts, filaments=(*found, *only_on_plate, *only_printed), content=None)


def _as_printed(on_plate: PlateFilament, spool: PlateFilament) -> PlateFilament:
    material = spool.material or on_plate.material
    is_same_material = (material or "").casefold() == (on_plate.material or "").casefold()

    return replace(
        on_plate,
        material=on_plate.material if is_same_material else material,
        colour=(
            on_plate.colour
            if (spool.colour or "").casefold() in ("", (on_plate.colour or "").casefold())
            else spool.colour
        ),
        # Speed, flow and the like belong to the material that the plate was sliced for.
        settings=on_plate.settings if is_same_material else {},
        is_used=True,
    )


def _holds(facts: PlateFacts, contents: Sequence[PlateContent]) -> bool:
    copies: dict[str | None, int] = {}

    for one in facts.objects or ():
        copies[one.revision] = copies.get(one.revision, 0) + one.copies

    return copies == {str(one.revision_id): one.copies for one in contents}

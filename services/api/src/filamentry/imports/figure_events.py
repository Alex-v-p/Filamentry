"""Files and typed figures that join a plate: E1 to E3, E5 to E7, E14, E16 and E17 of D3.

What the owner says about figures that are there already is in ``figure_answers.py``.
"""

from collections.abc import Collection, Sequence
from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.core.clock import local_timezone, utc_now
from filamentry.core.colours import colour_name
from filamentry.core.ids import new_id
from filamentry.core.quantities import format_decimal
from filamentry.core.signals import Provenance
from filamentry.imports import figure_facts, figure_store, plates, shapes
from filamentry.imports.contracts import ChannelRequirement, FilamentChoice, PlateContent
from filamentry.imports.figure_catch_up import catch_up, catch_up_model
from filamentry.imports.figure_facts import JoiningFile, PartLink
from filamentry.imports.figures.events import (
    ContentsSet,
    FiguresTyped,
    FileJoined,
)
from filamentry.imports.figures.facts import (
    FigureSet,
    Filament,
    Line,
    Moment,
    Origin,
    Placement,
    PlateFilament,
    PlateObject,
    with_filaments,
)
from filamentry.imports.figures.left_out import filaments_left_out
from filamentry.imports.figures.plate_state import PlateState
from filamentry.imports.figures.which_project import ProjectFile
from filamentry.imports.models import Estimate, ImportRecord, Plate, ProjectObject
from filamentry.imports.parsing.types import ParsedConflict, ParsedFile, ParsedPlate
from filamentry.imports.values import channel_to_json, has_figures
from filamentry.library import service as library


def join_plate(
    session: Session,
    actor: Actor,
    plate: Plate,
    file: JoiningFile,
    parsed_plate: ParsedPlate,
    task: UUID,
    *,
    is_confirmed: bool = False,
    is_moved: bool = False,
) -> PlateState:
    """Compares what the file says with the plate, and gives its figures their place.

    The same file never joins a plate twice, except when it ``is_moved`` to another revision of it.
    """
    revision_ids = {*file.given_to, *(UUID(revision) for revision in file.part_of)}
    state = catch_up(session, [plate.id], revision_ids=revision_ids)[plate.id]
    project = _project_in(session, file, parsed_plate)

    if project is None and not has_figures(parsed_plate):
        return state

    if not is_moved and figure_store.has_joined(session, plate.id, str(file.model_file_id)):
        return state

    row = _row_of_file(session, plate, file, parsed_plate) if has_figures(parsed_plate) else None
    figures = _figures_in(session, file, parsed_plate, row.id) if row is not None else None
    event = FileJoined(
        file=str(file.model_file_id),
        project=project,
        figures=figures,
        is_whole_project=file.is_whole_project,
        has_one_part=file.has_one_part,
        is_same_project_again=file.is_same_project_again,
        part_of=file.part_of,
        is_confirmed=is_confirmed,
    )
    state = figure_store.append(session, actor, plate.id, [event], task)

    if row is not None:
        # The same figures as those in use are no second set: the file was added to the first.
        if str(row.id) not in state.sets:
            session.delete(row)
            session.flush()

        plates.report_filaments(session, plate.model_id)

    return state


def _project_in(
    session: Session, file: JoiningFile, parsed_plate: ParsedPlate
) -> ProjectFile | None:
    if not figure_facts.can_be_project(file.parsed):
        return None

    facts = figure_facts.plate_facts(
        file.parsed, parsed_plate, content=file.content, links=file.links
    )

    return ProjectFile(
        file=str(file.model_file_id),
        facts=shapes.with_known_shapes(session, facts),
        saved_at=figure_facts.save_date_of(file.parsed, local_timezone(), utc_now()),
        drop=str(file.batch_id) if file.batch_id else None,
        has_figures=has_figures(parsed_plate),
    )


def _figures_in(
    session: Session, file: JoiningFile, parsed_plate: ParsedPlate, set_id: UUID
) -> FigureSet | None:
    figures = figure_facts.figures_of(
        file.parsed,
        parsed_plate,
        set_id=str(set_id),
        content=file.content,
        links=file.links,
        zone=local_timezone(),
        now=utc_now(),
    )

    if figures is None:
        return None

    return replace(
        figures,
        made_for=shapes.with_known_shapes(session, figures.made_for),
        file=str(file.model_file_id),
        drop=str(file.batch_id) if file.batch_id else None,
        given_to=frozenset(str(one) for one in file.given_to),
        for_filaments=as_filaments(file.for_filaments),
    )


def _row_of_file(
    session: Session, plate: Plate, file: JoiningFile, parsed_plate: ParsedPlate
) -> Estimate:
    slice_row = plates.slice_of_file(session, plate.id, file.model_file_id)
    channels = [
        ChannelRequirement(one.channel, one.material, None, one.colour_hex, one.grams)
        for one in parsed_plate.channels
    ]
    row = Estimate(
        id=new_id(),
        plate_id=plate.id,
        slice_id=slice_row.id if slice_row else None,
        model_file_id=file.model_file_id,
        source=Provenance.SLICER,
        origin=figure_facts.origin_of(file.parsed),
        channels=[channel_to_json(one) for one in channels],
        total_grams=parsed_plate.total_grams,
        duration_s=parsed_plate.duration_s,
        grams_include_waste=parsed_plate.grams_include_waste,
        conflicts=[_conflict_to_json(one) for one in parsed_plate.conflicts],
        colour_change_waste=parsed_plate.colour_change_waste,
        for_filaments=(
            None
            if file.for_filaments is None
            else [list(one.key) for one in as_filaments(file.for_filaments) or ()]
        ),
    )
    session.add(row)
    session.flush()

    return row


def _conflict_to_json(conflict: ParsedConflict) -> dict[str, Any]:
    return {
        "kind": conflict.kind.value,
        "values": [
            {"amount": format_decimal(one.amount), "origin": one.origin.value}
            for one in conflict.values
        ],
    }


# --- Figures that no file brings ------------------------------------------------------------------


def type_figures(
    session: Session,
    actor: Actor,
    plate: Plate,
    task: UUID,
    *,
    channels: Sequence[ChannelRequirement],
    total_grams: Decimal | None,
    duration_s: int | None,
    provenance: Provenance = Provenance.MANUAL,
    not_used: Collection[int] = (),
    for_filaments: Sequence[FilamentChoice] | None = None,
    grams_include_waste: bool | None = None,
) -> Estimate:
    """Made for the plate as it is now, so they count at once when they are complete."""
    state = catch_up(session, [plate.id])[plate.id]
    chosen = as_filaments(for_filaments)
    channels = with_every_filament(filaments_for(state, chosen), channels)
    before = state.in_use(chosen)
    used = [one for one in channels if one.channel not in not_used and one.grams != 0]
    # The mark goes with the owner's "Yes" to flushed filament, and with nothing else.
    misses_waste = (
        before is not None
        and before.figures.misses_waste
        and not grams_include_waste
        and len(used) >= 2
    )
    row = Estimate(
        id=new_id(),
        plate_id=plate.id,
        slice_id=None,
        model_file_id=None,
        source=provenance,
        origin=Origin.TYPED,
        channels=typed_channels(channels, not_used),
        total_grams=total_grams,
        duration_s=duration_s,
        grams_include_waste=grams_include_waste,
        conflicts=[],
        colour_change_waste="probably_missing" if misses_waste else None,
        for_filaments=None if chosen is None else [list(one.key) for one in chosen],
    )
    session.add(row)
    session.flush()
    figures = FigureSet(
        id=str(row.id),
        origin=Origin.TYPED,
        lines=as_lines(channels, not_used),
        total_grams=total_grams,
        duration_s=duration_s,
        for_filaments=chosen,
        misses_waste=misses_waste,
    )
    figure_store.append(session, actor, plate.id, [FiguresTyped(figures)], task)

    if provenance is Provenance.SLICER:
        plates.report_filaments(session, plate.model_id)

    return row


def typed_channels(
    channels: Sequence[ChannelRequirement], not_used: Collection[int] = ()
) -> list[dict[str, Any]]:
    """As the row of the figures keeps them."""
    return [
        {**channel_to_json(one), **({"not_used": True} if one.channel in not_used else {})}
        for one in channels
    ]


def filaments_for(
    state: PlateState, chosen: tuple[Filament, ...] | None
) -> tuple[PlateFilament, ...]:
    """What the plate prints with, or would with another filament chosen for it."""
    facts = state.now().facts

    if chosen is not None:
        facts = with_filaments(facts, chosen)

    return facts.filaments or ()


def with_every_filament(
    filaments: Sequence[PlateFilament], channels: Sequence[ChannelRequirement]
) -> list[ChannelRequirement]:
    """The given channels, and one with unknown grams for every filament that is surely used but
    wasn't named: a colour without grams is unknown, never none (D2)."""
    completed = list(channels)
    taken = {one.channel for one in channels}

    for filament in filaments_left_out(filaments, as_lines(channels)):
        number = filament.channel

        if number is None or number in taken:
            number = max(taken, default=0) + 1

        taken.add(number)
        completed.append(ChannelRequirement(number, filament.material, filament.colour, None, None))

    return completed


def as_lines(
    channels: Sequence[ChannelRequirement], not_used: Collection[int] = ()
) -> tuple[Line, ...]:
    return tuple(
        Line(
            one.channel,
            one.grams,
            one.material,
            colour_name(one.colour_name, one.colour_hex),
            not_used=one.channel in not_used,
        )
        for one in channels
    )


def as_filaments(choices: Sequence[FilamentChoice] | None) -> tuple[Filament, ...] | None:
    if choices is None:
        return None

    return tuple(Filament(one.material, one.colour_name) for one in choices)


def change_contents(
    session: Session, actor: Actor, plate: Plate, contents: Sequence[PlateContent]
) -> None:
    """E11, for a plate by hand: other parts or copies. Filling in the unknown is no change."""
    task = figure_store.new_task()
    # The plate knows the shapes of these revisions before they are on it.
    revision_ids = [one.revision_id for one in contents]
    state = catch_up(session, [plate.id], revision_ids=revision_ids)[plate.id]
    plates.set_contents(session, plate.id, contents)
    refs = library.revision_refs(session, [one.revision_id for one in contents])
    objects = tuple(
        PlateObject(
            (Placement(one.copies),),
            part=str(refs[one.revision_id].part_id),
            revision=str(one.revision_id),
        )
        for one in contents
    )
    event = ContentsSet(
        objects,
        local_moment(utc_now()),
        is_change=bool(state.contents),
        is_entered=True,
        named_objects=dict(plate.objects) or None,
    )
    figure_store.append(session, actor, plate.id, [event], task)
    # The plate prints the revision in use, also when an older one was entered.
    catch_up(session, [plate.id])


# --- After linking ---


def follow_links(session: Session, model_id: UUID) -> None:
    """After objects were linked to parts: their revisions get a shape, and the plates know it."""
    _note_shapes_of_linked_objects(session, model_id)
    catch_up_model(session, model_id)


def _note_shapes_of_linked_objects(session: Session, model_id: UUID) -> None:
    session.flush()
    records = session.scalars(
        select(ImportRecord)
        .where(
            ImportRecord.model_id == model_id,
            ImportRecord.project_id.is_not(None),
            ImportRecord.model_file_id.is_not(None),
            ImportRecord.found.is_not(None),
        )
        .order_by(ImportRecord.model_file_id)
    ).all()
    project_ids = {record.project_id for record in records}
    rows = session.scalars(
        select(ProjectObject).where(
            ProjectObject.project_id.in_(project_ids), ProjectObject.revision_id.is_not(None)
        )
    ).all()
    refs = library.revision_refs(session, [row.revision_id for row in rows if row.revision_id])

    for record in records:
        parsed = ParsedFile.model_validate(record.found)
        shapes_in_file = {entry.key: entry.fingerprint for entry in parsed.objects}
        links = {
            row.key: PartLink(str(refs[row.revision_id].part_id), str(row.revision_id))
            for row in rows
            # An older version of the project can have another shape under the same name.
            if row.project_id == record.project_id
            and row.revision_id in refs
            and row.key in shapes_in_file
            and shapes_in_file[row.key] == row.fingerprint
        }

        if links and record.model_file_id is not None:
            shapes.note_file(
                session,
                JoiningFile(
                    parsed, record.model_file_id, record.stored_file_id, record.batch_id, links
                ),
                # The owner said which part these objects are, so also which revision they show.
                accepted_part_ids={UUID(link.part) for link in links.values()},
            )


def local_moment(at: datetime) -> Moment:
    return figure_facts.moment_at(at, local_timezone())

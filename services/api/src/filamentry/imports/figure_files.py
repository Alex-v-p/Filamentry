"""Files that are read again or give another shape: E17, E22 and E23 of docs/design/D3.md."""

from collections.abc import Collection
from dataclasses import replace
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.core.clock import local_timezone, utc_now
from filamentry.imports import (
    figure_facts,
    figure_history,
    figure_store,
    figure_takeovers,
    figure_unit_queue,
    shapes,
)
from filamentry.imports.figure_catch_up import catch_up, plates_with
from filamentry.imports.figure_facts import JoiningFile, PartLink
from filamentry.imports.figures.events import (
    FileJoined,
    FileReadAgain,
    ShapeGiven,
    UnitChanged,
)
from filamentry.imports.figures.facts import PlateObject
from filamentry.imports.models import ImportRecord, Plate, PlateEvent, ProjectObject
from filamentry.imports.parsing.types import ParsedFile
from filamentry.imports.values import plate_key
from filamentry.library import service as library
from filamentry.library.units import UnitsChanged

# --- What is known about a file -------------------------------------------------------------------


def record_of(session: Session, model_file_id: UUID) -> ImportRecord | None:
    return session.scalar(
        select(ImportRecord)
        .where(ImportRecord.model_file_id == model_file_id, ImportRecord.found.is_not(None))
        .order_by(ImportRecord.id.desc())
        .limit(1)
    )


def joining_again(session: Session, record: ImportRecord, model_file_id: UUID) -> JoiningFile:
    """The file as it was read, with what its objects are linked to now."""
    rows = session.execute(
        select(ProjectObject.key, ProjectObject.revision_id).where(
            ProjectObject.project_id == record.project_id, ProjectObject.revision_id.is_not(None)
        )
    ).all()
    refs = library.revision_refs(session, [row.revision_id for row in rows])

    return JoiningFile(
        parsed=ParsedFile.model_validate(record.found),
        model_file_id=model_file_id,
        stored_file_id=record.stored_file_id,
        batch_id=record.batch_id,
        links={
            key: PartLink(str(refs[revision_id].part_id), str(revision_id))
            for key, revision_id in rows
            if revision_id in refs
        },
    )


def plates_that_know(session: Session, model_file_id: UUID) -> list[UUID]:
    """Every plate that the file joined, or that learned a shape from it."""
    session.flush()
    kinds = (FileJoined.__name__, ShapeGiven.__name__)

    return list(
        session.scalars(
            select(PlateEvent.plate_id)
            .where(
                PlateEvent.kind.in_(kinds),
                PlateEvent.payload["file"].as_string() == str(model_file_id),
            )
            .distinct()
        )
    )


# --- Read again, another shape, another unit ------------------------------------------------------


def read_again(session: Session, actor: Actor, model_file_id: UUID) -> None:
    """E17: call it once the record holds what the reader finds in the same content now."""
    record = record_of(session, model_file_id)

    if record is None:
        return

    file = joining_again(session, record, model_file_id)
    plate_ids = plates_that_know(session, model_file_id)
    before = {plate_id: state.project for plate_id, state in catch_up(session, plate_ids).items()}
    after = {}
    task = figure_store.new_task()
    plates = session.scalars(select(Plate).where(Plate.id.in_(plate_ids)).order_by(Plate.id))

    for plate in plates.all():
        found = next(
            (
                one
                for one in file.parsed.plates
                if plate_key(one.slicer_plate_id) == plate_key(plate.slicer_plate_id)
            ),
            file.parsed.plates[0] if len(file.parsed.plates) == 1 else None,
        )

        if found is None:
            continue

        project, sliced = (
            shapes.with_known_shapes(
                session, read(file.parsed, found, content=file.content, links=file.links)
            )
            for read in (figure_facts.plate_facts, figure_facts.sliced_facts)
        )
        event = FileReadAgain(
            file=str(model_file_id),
            facts=project,
            made_for=sliced,
            saved_at=figure_facts.save_date_of(file.parsed, local_timezone(), utc_now()),
            sliced_at=figure_facts.moment_of(found.sliced_at, local_timezone()),
        )
        after[plate.id] = figure_store.append(session, actor, plate.id, [event], task)

    if record.model_id is not None:
        # A save date that was found can decide an open question.
        takeovers = figure_takeovers.between(before, after)
        figure_history.record_projects_replaced(session, record.model_id, takeovers)


def shape_given(
    session: Session,
    revision_id: UUID,
    model_file_id: UUID,
    *,
    is_accepted_beside: bool = False,
) -> None:
    """E22, "Add it to revision b": the revision has the shape of this file from now on.

    ``is_accepted_beside``: "sliced again", so the revision keeps its shape and accepts this too.
    Call it before the file joins a plate.
    """
    record = record_of(session, model_file_id)

    if record is None:
        return

    file = joining_again(session, record, model_file_id)
    linked = {key for key, link in file.links.items() if link.revision == str(revision_id)}
    found = [
        figure_facts.shape_of_object(entry, unread_in=file.unread_in)
        for entry in file.parsed.objects
        if not file.links or entry.key in linked
    ]
    shapes.register(
        session,
        revision_id,
        model_file_id,
        found,
        batch_id=record.batch_id,
        has_save_date=file.parsed.saved_at is not None,
        is_accepted_beside=is_accepted_beside,
        comes_back=True,
    )
    catch_up(session, plates_with(session, [revision_id]))

    if figure_unit_queue.names_no_unit(file.parsed):
        figure_unit_queue.read_in_unit_later(session, [revision_id], only_with_unit=True)


def unit_changed(session: Session, actor: Actor, revision_ids: Collection[UUID]) -> None:
    """E23, for a record that holds the shape of the STL in the new unit."""
    for revision_id in sorted(revision_ids):
        model_file_id = shapes.giving_file(session, revision_id)
        record = record_of(session, model_file_id) if model_file_id else None

        if model_file_id is None or record is None:
            continue

        parsed = ParsedFile.model_validate(record.found)
        found = tuple(figure_facts.shape_of_object(entry) for entry in parsed.objects)
        shape_in_unit(session, actor, revision_id, model_file_id, found)


def shape_in_unit(
    session: Session,
    actor: Actor,
    revision_id: UUID,
    model_file_id: UUID,
    found: tuple[PlateObject, ...],
) -> None:
    """E23: the STL that gave the revision its shape, as it was read in the unit that counts now.

    A repeat changes nothing. The project that a plate gets by it has no entry in the history: that
    of the unit has the undo.
    """
    found = shapes.under_known_names(session, found)
    plate_ids = {*plates_with(session, [revision_id]), *plates_that_know(session, model_file_id)}
    catch_up(session, plate_ids)
    shapes.set_in_unit(session, revision_id, model_file_id, found)
    task = figure_store.new_task()

    for plate_id, state in figure_store.read_states(session, sorted(plate_ids)).items():
        known = state.revisions.get(str(revision_id))

        if known is None:
            continue

        event = UnitChanged(
            str(revision_id),
            tuple(replace(one, part=known.part, revision=str(revision_id)) for one in found),
            str(model_file_id),
        )

        if known.in_another_unit(str(model_file_id), event.shapes) != known:
            figure_store.append(session, actor, plate_id, [event], task)


def units_changed(session: Session, event: UnitsChanged) -> None:
    """Listens to the library, which has the unit of a revision. The page doesn't wait for it."""
    figure_unit_queue.read_in_unit_later(session, event.revision_ids)

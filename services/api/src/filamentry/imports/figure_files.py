"""Files that move, go or are read again (E14 to E17, E22, E23), and the last good print (E6)."""

from collections.abc import Collection, Iterable, Sequence
from dataclasses import replace
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import APP, Actor
from filamentry.core.clock import local_timezone, utc_now
from filamentry.core.ids import new_id
from filamentry.core.signals import Provenance
from filamentry.imports import figure_facts, figure_store, shapes
from filamentry.imports.contracts import LastPrint, PlateContent
from filamentry.imports.figure_catch_up import catch_up, plates_with
from filamentry.imports.figure_events import as_lines, join_plate
from filamentry.imports.figure_facts import JoiningFile, PartLink
from filamentry.imports.figures.events import (
    FileGone,
    FileJoined,
    FileReadAgain,
    LastPrintRecorded,
    ShapeGiven,
    UnitChanged,
)
from filamentry.imports.figures.facts import FigureSet, Origin, Placement, PlateFacts, PlateObject
from filamentry.imports.figures.which_project import Gone
from filamentry.imports.models import Estimate, ImportRecord, Plate, PlateEvent, ProjectObject
from filamentry.imports.parsing.types import ParsedFile
from filamentry.imports.values import channel_to_json, plate_key
from filamentry.library import service as library

# --- What is known about a file -------------------------------------------------------------------


def _record_of(session: Session, model_file_id: UUID) -> ImportRecord | None:
    return session.scalar(
        select(ImportRecord)
        .where(ImportRecord.model_file_id == model_file_id, ImportRecord.found.is_not(None))
        .order_by(ImportRecord.id.desc())
        .limit(1)
    )


def _joining(session: Session, record: ImportRecord, model_file_id: UUID) -> JoiningFile:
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


def _plates_that_know(session: Session, model_file_id: UUID) -> list[UUID]:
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


# --- Gone, moved and replaced ---------------------------------------------------------------------


def file_deleted(session: Session, actor: Actor, model_file_id: UUID) -> None:
    """E15: the figures stay with the plate. A project keeps its settings and date there."""
    _leave(session, actor, model_file_id, Gone.DELETED)


def file_replaced(session: Session, actor: Actor, model_file_id: UUID) -> None:
    """E16: the old content is gone, and the new content joins as a new file (``join_plate``)."""
    _leave(session, actor, model_file_id, Gone.DELETED)


def _leave(session: Session, actor: Actor, model_file_id: UUID, how: Gone) -> list[UUID]:
    plate_ids = _plates_that_know(session, model_file_id)
    catch_up(session, plate_ids)
    shapes.mark_gone(session, model_file_id)
    task = figure_store.new_task()

    for plate_id in sorted(plate_ids):
        event = FileGone(str(model_file_id), how)
        figure_store.append(session, actor, plate_id, [event], task)

    return plate_ids


def file_moved(
    session: Session, actor: Actor, model_file_id: UUID, from_id: UUID, to_id: UUID
) -> list[UUID]:
    """E14: the file leaves one revision with its figures, and is a new file at the other one.

    Returns the plates that it joined there. Empty: no single plate prints only that revision, so
    the owner has to say which plate the figures are for.
    """
    record = _record_of(session, model_file_id)
    _leave(session, actor, model_file_id, Gone.MOVED)

    if record is None:
        return []

    file = _moved_file(session, _joining(session, record, model_file_id), from_id, to_id)
    shapes.note_file(session, file)
    targets = _plates_of_only(session, to_id)

    if len(targets) != 1 or len(file.parsed.plates) != 1:
        catch_up(session, plates_with(session, [to_id]))
        return []

    plate = session.get_one(Plate, targets[0])
    join_plate(
        session, actor, plate, file, file.parsed.plates[0], figure_store.new_task(), is_moved=True
    )

    return [plate.id]


def _moved_file(session: Session, file: JoiningFile, from_id: UUID, to_id: UUID) -> JoiningFile:
    ref = library.revision_refs(session, [to_id])[to_id]
    target = PartLink(str(ref.part_id), str(to_id))
    links = {
        key: target if link.revision == str(from_id) else link for key, link in file.links.items()
    }

    # A file without objects was about the one revision that it was filed under.
    if not links:
        links = {entry.key: target for entry in file.parsed.objects}

    return replace(
        file,
        links=links,
        given_to=frozenset({to_id}),
        named_parts={target.revision: target.part},
    )


def _plates_of_only(session: Session, revision_id: UUID) -> list[UUID]:
    """Plates that print this revision alone, or that did or can once it is in use."""
    ref = library.revision_refs(session, [revision_id])[revision_id]
    of_part = [
        revision.revision_id
        for part in library.parts_of(session, ref.model_id)
        if part.part_id == ref.part_id
        for revision in ([part.best_revision] if part.best_revision else [])
    ]
    plate_ids = plates_with(session, [revision_id, *of_part])
    states = catch_up(session, plate_ids)

    return [plate_id for plate_id in plate_ids if len(states[plate_id].contents) == 1]


# --- Read again, another shape, another unit ------------------------------------------------------


def read_again(session: Session, actor: Actor, model_file_id: UUID) -> None:
    """E17: call it once the record holds what the reader finds in the same content now."""
    record = _record_of(session, model_file_id)

    if record is None:
        return

    file = _joining(session, record, model_file_id)
    plate_ids = _plates_that_know(session, model_file_id)
    catch_up(session, plate_ids)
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
        figure_store.append(session, actor, plate.id, [event], task)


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
    record = _record_of(session, model_file_id)

    if record is None:
        return

    file = _joining(session, record, model_file_id)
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
    )
    catch_up(session, plates_with(session, [revision_id]))


def unit_changed(session: Session, actor: Actor, revision_ids: Collection[UUID]) -> None:
    """E23: call it once the record of the STL holds its shape in the new unit."""
    task = figure_store.new_task()

    for revision_id in sorted(revision_ids):
        model_file_id = shapes.shape_file(session, revision_id)
        record = _record_of(session, model_file_id) if model_file_id else None

        if model_file_id is None or record is None:
            continue

        parsed = ParsedFile.model_validate(record.found)
        found = tuple(figure_facts.shape_of_object(entry) for entry in parsed.objects)
        plate_ids = plates_with(session, [revision_id])
        catch_up(session, plate_ids)
        shapes.replace_shapes(session, revision_id, model_file_id, found)

        for plate_id in sorted(plate_ids):
            event = UnitChanged(str(revision_id), found)
            figure_store.append(session, actor, plate_id, [event], task)


# --- The last good print --------------------------------------------------------------------------


def record_last_print(session: Session, plate_id: UUID, print_: LastPrint) -> None:
    """E6: a print of this plate was confirmed Good, with its grams and time.

    The same print twice changes nothing. Its figures only count while nothing else is current.
    """
    plate = session.get(Plate, plate_id)
    file = f"print:{print_.attempt_id}"

    if plate is None or not print_.channels:
        return

    catch_up(session, [plate_id])

    if _knows_print(session, plate_id, file):
        return

    row = Estimate(
        id=new_id(),
        plate_id=plate_id,
        source=Provenance.HISTORICAL,
        origin=Origin.LAST_PRINT,
        channels=[channel_to_json(one) for one in print_.channels],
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
        made_for=_plate_at_start(session, plate_id, print_),
        lines=as_lines(print_.channels),
        duration_s=print_.duration_s,
        file=file,
    )
    event = LastPrintRecorded(figures)
    figure_store.append(session, APP, plate_id, [event], figure_store.new_task())


def _knows_print(session: Session, plate_id: UUID, file: str) -> bool:
    found = session.scalar(
        select(PlateEvent.id)
        .where(
            PlateEvent.plate_id == plate_id,
            PlateEvent.kind == LastPrintRecorded.__name__,
            PlateEvent.payload["figures"]["file"].as_string() == file,
        )
        .limit(1)
    )

    return found is not None


def _plate_at_start(session: Session, plate_id: UUID, print_: LastPrint) -> PlateFacts:
    """Not known when it started, or what was on the plate: not known here either."""
    if print_.started_at is None:
        return PlateFacts()

    facts = figure_store.state_at(session, plate_id, print_.started_at).now().facts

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


def _holds(facts: PlateFacts, contents: Sequence[PlateContent]) -> bool:
    copies: dict[str | None, int] = {}

    for one in facts.objects or ():
        copies[one.revision] = copies.get(one.revision, 0) + one.copies

    return copies == {str(one.revision_id): one.copies for one in contents}

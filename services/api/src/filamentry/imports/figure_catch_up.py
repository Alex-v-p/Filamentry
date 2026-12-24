"""Telling a plate what happened outside its own events, before anything is worked out from them.

Parts are linked, merged or split, revisions come into use and files bring shapes, and not all of
that is about one plate. ``missing_events`` compares what a plate knows with how it is, so nothing
is missed whoever changed it. A read applies the result without storing it.
"""

from collections import defaultdict
from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import APP
from filamentry.core.clock import local_timezone, utc_now
from filamentry.imports import figure_store, shapes
from filamentry.imports.contracts import PlateContent
from filamentry.imports.figure_facts import moment_at
from filamentry.imports.figures.events import ContentsSet, Event, RevisionInUse
from filamentry.imports.figures.facts import Moment, Placement, PlateFacts, PlateObject
from filamentry.imports.figures.fold import apply
from filamentry.imports.figures.plate_state import PlateState, as_contents
from filamentry.imports.models import Plate, PlateContentRow, ProjectObject, RevisionShapeRow
from filamentry.imports.plates import content_of
from filamentry.library import service as library
from filamentry.library.in_use import RevisionInUse as RevisionInUseNow


@dataclass(frozen=True)
class _Around:
    """What some plates have to know, read at once."""

    contents: Mapping[UUID, Sequence[PlateContent]]
    part_of: Mapping[UUID, UUID]  # per revision
    in_use: Mapping[UUID, UUID]  # per part
    shapes: Mapping[UUID, Sequence[RevisionShapeRow]]  # per revision
    links: Mapping[UUID, Mapping[str, UUID]]  # per plate, object key to revision
    now: Moment


def present_states(session: Session, plate_ids: Collection[UUID]) -> dict[UUID, PlateState]:
    """Every plate as it is now, in a fixed number of queries. Nothing is stored."""
    states = figure_store.read_states(session, plate_ids)
    around = _read_around(session, plate_ids, states)
    present = {}

    for plate_id in plate_ids:
        state = states.get(plate_id, PlateState())

        for event in missing_events(plate_id, state, around):
            state = apply(state, event, 0)

        present[plate_id] = state

    return present


def catch_up(
    session: Session,
    plate_ids: Collection[UUID],
    *,
    revision_ids: Collection[UUID] = (),
    task: UUID | None = None,
) -> dict[UUID, PlateState]:
    """The same, stored. The plates are locked in ID order first.

    ``revision_ids``: revisions that something is about to be said about on these plates, so they
    have to know the shapes of those as well.

    These events are a task of their own: undoing what the owner did next leaves them alone.
    ``task``: they follow from that act, so its undo takes them back too.
    """
    task = task or figure_store.new_task()
    figure_store.lock_plates(session, plate_ids)
    states = figure_store.read_states(session, plate_ids)
    around = _read_around(session, plate_ids, states, revision_ids)

    return {
        plate_id: figure_store.append(
            session,
            APP,
            plate_id,
            missing_events(plate_id, states.get(plate_id, PlateState()), around, revision_ids),
            task,
        )
        for plate_id in sorted(plate_ids)
    }


def catch_up_model(session: Session, model_id: UUID) -> None:
    session.flush()
    plate_ids = session.scalars(select(Plate.id).where(Plate.model_id == model_id)).all()
    catch_up(session, plate_ids)


def revision_in_use(session: Session, event: RevisionInUseNow) -> None:
    """Listens to the library: the plates with that part hold the revision in use now (E9)."""
    plate_ids = [
        plate_id
        for plate_id in plates_with(session, event.revision_ids)
        if not _holds(session, plate_id, event)
    ]

    if plate_ids:
        catch_up(session, plate_ids)


def _holds(session: Session, plate_id: UUID, event: RevisionInUseNow) -> bool:
    on_plate = session.scalars(
        select(PlateContentRow.revision_id).where(
            PlateContentRow.plate_id == plate_id,
            PlateContentRow.revision_id.in_(event.revision_ids),
        )
    ).all()

    return list(on_plate) == [event.revision_id]


def plates_with(session: Session, revision_ids: Collection[UUID]) -> list[UUID]:
    session.flush()
    statement = (
        select(PlateContentRow.plate_id)
        .where(PlateContentRow.revision_id.in_(revision_ids))
        .distinct()
    )

    return list(session.scalars(statement))


# --- What a plate doesn't know yet ----------------------------------------------------------------


def missing_events(
    plate_id: UUID,
    state: PlateState,
    around: _Around,
    also: Collection[UUID] = (),
) -> list[Event]:
    """Shapes first, then the parts, then which revision of them is in use."""
    contents = around.contents.get(plate_id, ())
    revision_ids = {one.revision_id for one in contents} | set(also)
    revision_ids |= {UUID(revision) for revision in state.revisions}
    parts_here = [around.part_of.get(one.revision_id) for one in contents]
    revision_ids |= {
        in_use for part_id in parts_here if part_id and (in_use := around.in_use.get(part_id))
    }
    events: list[Event] = []

    for revision_id in sorted(revision_ids):
        known = state.revisions.get(str(revision_id))
        part_id = around.part_of.get(revision_id)

        if part_id is not None:
            rows = around.shapes.get(revision_id, ())
            events += shapes.events_of(rows, revision_id, part_id, known)

    wanted = tuple(_content(one, around) for one in contents)
    links = _links(around.links.get(plate_id, {}), around)

    if _differs(state, wanted) or _has_unlinked(state, links):
        events.append(ContentsSet(wanted, around.now, links=tuple(links.values())))

    for one in wanted:
        in_use = around.in_use.get(UUID(one.part)) if one.part else None

        if in_use is not None and str(in_use) != one.revision:
            events.append(RevisionInUse(one.part or "", str(in_use), around.now))

    return events


def _content(one: PlateContent, around: _Around) -> PlateObject:
    part_id = around.part_of.get(one.revision_id)

    return PlateObject(
        (Placement(one.copies),),
        part=str(part_id) if part_id else None,
        revision=str(one.revision_id),
    )


def _links(of_plate: Mapping[str, UUID], around: _Around) -> dict[str, PlateObject]:
    """What the objects of its file are; without copies, because those are in the contents."""
    return {
        key: PlateObject(
            (), name=key, part=str(around.part_of[revision_id]), revision=str(revision_id)
        )
        for key, revision_id in of_plate.items()
        if revision_id in around.part_of
    }


def _differs(state: PlateState, wanted: Sequence[PlateObject]) -> bool:
    return set(as_contents(wanted)) != set(state.contents)


def _has_unlinked(state: PlateState, links: Mapping[str, PlateObject]) -> bool:
    """Whether a file on this plate has an object that is linked to another part by now."""
    return any(
        one.name in links and one.part != links[one.name].part
        for facts in _facts_in(state)
        for one in facts.objects or ()
        if one.name is not None
    )


def _facts_in(state: PlateState) -> Iterator[PlateFacts]:
    yield from (here.file.facts for here in state.projects)
    yield from (question.new.facts for question in state.questions)
    yield from (entry.figures.made_for for entry in state.sets.values())


# --- Reading --------------------------------------------------------------------------------------


def _read_around(
    session: Session,
    plate_ids: Collection[UUID],
    states: Mapping[UUID, PlateState],
    also: Collection[UUID] = (),
) -> _Around:
    contents: defaultdict[UUID, list[PlateContent]] = defaultdict(list)

    for row in session.scalars(
        select(PlateContentRow)
        .where(PlateContentRow.plate_id.in_(plate_ids))
        .order_by(PlateContentRow.plate_id, PlateContentRow.revision_id)
    ):
        contents[row.plate_id].append(content_of(row))

    links = _read_links(session, plate_ids)
    revision_ids = {one.revision_id for on_plate in contents.values() for one in on_plate}
    revision_ids |= set(also)
    revision_ids |= {UUID(one) for state in states.values() for one in state.revisions}
    revision_ids |= {one for of_plate in links.values() for one in of_plate.values()}
    refs = library.revision_refs(session, list(revision_ids))
    parts = library.parts_of_models(session, {ref.model_id for ref in refs.values()})
    in_use = {
        part.part_id: part.best_revision
        for of_model in parts.values()
        for part in of_model
        if part.best_revision is not None
    }
    part_of = {revision_id: ref.part_id for revision_id, ref in refs.items()}
    part_of |= {best.revision_id: part_id for part_id, best in in_use.items()}

    return _Around(
        contents=contents,
        part_of=part_of,
        in_use={part_id: best.revision_id for part_id, best in in_use.items()},
        shapes=shapes.rows_of(session, set(part_of)),
        links=links,
        now=moment_at(utc_now(), local_timezone()),
    )


def _read_links(session: Session, plate_ids: Collection[UUID]) -> dict[UUID, dict[str, UUID]]:
    rows = session.execute(
        select(Plate.id, ProjectObject.key, ProjectObject.revision_id)
        .join(ProjectObject, ProjectObject.project_id == Plate.project_id)
        .where(Plate.id.in_(plate_ids), ProjectObject.revision_id.is_not(None))
    )
    links: defaultdict[UUID, dict[str, UUID]] = defaultdict(dict)

    for plate_id, key, revision_id in rows:
        if revision_id is not None:
            links[plate_id][key] = revision_id

    return links

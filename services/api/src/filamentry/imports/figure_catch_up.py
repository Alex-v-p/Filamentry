"""Telling a plate what happened outside its own events, before anything is worked out from them.

Parts are linked, merged or split, revisions come into use and files bring shapes, and not all of
that is about one plate. ``missing_events`` compares what a plate knows with how it is, so nothing
is missed whoever changed it. A read applies the result without storing it.
"""

from collections import Counter, defaultdict
from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import APP
from filamentry.core.clock import local_timezone, utc_now
from filamentry.imports import figure_store, shapes
from filamentry.imports.contracts import PlateContent
from filamentry.imports.figure_facts import moment_at
from filamentry.imports.figures.events import ContentsSet, Event, PartsLinked, RevisionInUse
from filamentry.imports.figures.facts import Moment, Placement, PlateFacts, PlateObject
from filamentry.imports.figures.fill_in import linked_to
from filamentry.imports.figures.fold import apply
from filamentry.imports.figures.plate_state import PlateState
from filamentry.imports.models import Plate, PlateContentRow, ProjectObject, RevisionShapeRow
from filamentry.imports.plates import content_of
from filamentry.library import service as library
from filamentry.library.in_use import RevisionInUse as RevisionInUseNow

# Object key to the revision that it is, with the shape that it has in the last file.
type _Links = Mapping[str, tuple[UUID, str | None]]


@dataclass(frozen=True)
class _Around:
    """What some plates have to know, read at once."""

    contents: Mapping[UUID, Sequence[PlateContent]]
    part_of: Mapping[UUID, UUID]  # per revision
    in_use: Mapping[UUID, UUID]  # per part
    shapes: Mapping[UUID, Sequence[RevisionShapeRow]]  # per revision
    links: Mapping[UUID, _Links]  # per plate
    merged: Mapping[UUID, frozenset[UUID]]  # per part, the ones that were merged into it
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
    around = _read_around(session, plate_ids, states, revision_ids, is_stored=True)
    caught_up = {}

    for plate_id in sorted(plate_ids):
        state = states.get(plate_id, PlateState())
        events = missing_events(plate_id, state, around, revision_ids)
        caught_up[plate_id] = figure_store.append(session, APP, plate_id, events, task)

        # Reading the objects of a file again writes its own numbers, without what was set here.
        if not events and _is_told_otherwise(state, around.contents.get(plate_id, ())):
            figure_store.store_what_is_on_it(session, plate_id, state)

    return caught_up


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
    """Shapes first, then the parts, then which revision of them is in use.

    Links and parts are told as such, never as a new number of copies: that one would stay behind
    when what it follows from is undone.
    """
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

    merged = _merged_into(parts_here, around)
    linked = _parts_linked(state, around.links.get(plate_id, {}), around, merged)

    if linked is not None:
        events.append(linked)

    present = state

    for event in events:
        present = apply(present, event, 0)

    wanted = tuple(_content(one, around) for one in contents)

    if _is_told_otherwise(state, contents) and not _follows_from(present, wanted):
        event = ContentsSet(wanted, around.now)
        events.append(event)
        present = apply(present, event, 0)

    # Taking a revision into use can put it on the plate in place of another one of its part.
    in_table = {one.part: one.revision for one in wanted}

    for one in present.contents:
        part = one.part or ""
        in_use = around.in_use.get(UUID(part)) if part else None
        revision = str(in_use) if in_use is not None else in_table.get(part)

        if revision is not None and revision != one.revision:
            events.append(RevisionInUse(part, revision, around.now))

    return events


def _is_told_otherwise(state: PlateState, contents: Sequence[PlateContent]) -> bool:
    """Whether somebody wrote what is on the plate since its state was stored."""
    stored: Counter[str | None] = Counter()

    for one in state.contents:
        stored[one.revision] += one.copies

    return stored != {str(one.revision_id): one.copies for one in contents}


def _follows_from(state: PlateState, wanted: Sequence[PlateObject]) -> bool:
    """Whether that is only what the plate knows already: from its project, or as it was told."""
    project = state.project

    if project is not None and any(one.revision for one in project.file.facts.objects or ()):
        return True

    copies = _copies_per_part(wanted)
    as_told = replace(state.parts, copies_set=()).contents(state.told)

    return copies in (_copies_per_part(as_told), _copies_per_part(state.contents))


def _copies_per_part(contents: Sequence[PlateObject]) -> Counter[str | None]:
    copies: Counter[str | None] = Counter()

    for one in contents:
        copies[one.part] += one.copies

    return copies


def _parts_linked(
    state: PlateState, of_plate: _Links, around: _Around, merged: frozenset[str]
) -> PartsLinked | None:
    """None: every object and revision that the plate knows is of the part that it is now."""
    parts = {
        revision: str(part_id)
        for revision, part in state.part_of.items()
        if (part_id := around.part_of.get(UUID(revision))) is not None and str(part_id) != part
    }
    links = _links(of_plate, around)
    link = linked_to(links, parts)
    is_linked = all(link(facts) == facts for facts in _facts_in(state))

    if is_linked and not parts and merged <= state.parts.known:
        return None

    return PartsLinked(parts, state.parts.split_off(parts, merged), links, merged)


def _merged_into(part_ids: Collection[UUID | None], around: _Around) -> frozenset[str]:
    """Told while the merge stands: once it is undone nobody knows any more that they were one."""
    return frozenset(
        str(merged)
        for part_id in part_ids
        if part_id is not None
        for merged in around.merged.get(part_id, ())
    )


def _content(one: PlateContent, around: _Around) -> PlateObject:
    part_id = around.part_of.get(one.revision_id)

    return PlateObject(
        (Placement(one.copies),),
        part=str(part_id) if part_id else None,
        revision=str(one.revision_id),
    )


def _links(of_plate: _Links, around: _Around) -> tuple[PlateObject, ...]:
    """What the objects of its file are; without copies, because the file says those itself."""
    return tuple(
        PlateObject(
            (Placement(0, placed_shape=fingerprint),),
            name=key,
            part=str(around.part_of[revision_id]),
            revision=str(revision_id),
        )
        for key, (revision_id, fingerprint) in of_plate.items()
        if revision_id in around.part_of
    )


def _facts_in(state: PlateState) -> Iterator[PlateFacts]:
    yield PlateFacts(objects=state.told)
    yield from (here.file.facts for here in state.projects)
    yield from (question.new.facts for question in (*state.questions, *state.waiting))
    yield from (entry.figures.made_for for entry in state.sets.values())


# --- Reading --------------------------------------------------------------------------------------


def _read_around(
    session: Session,
    plate_ids: Collection[UUID],
    states: Mapping[UUID, PlateState],
    also: Collection[UUID] = (),
    *,
    is_stored: bool = False,
) -> _Around:
    """``is_stored``: the plates remember which parts were merged, for when that is undone."""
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
    revision_ids |= {
        UUID(one) for state in states.values() for one in (*state.revisions, *state.part_of)
    }
    revision_ids |= {one for of_plate in links.values() for one, _ in of_plate.values()}
    refs = library.revision_refs(session, list(revision_ids))
    model_ids = {ref.model_id for ref in refs.values()}
    parts = library.parts_of_models(session, model_ids)
    in_use = {
        part.part_id: part.best_revision
        for of_model in parts.values()
        for part in of_model
        if part.best_revision is not None
    }
    part_of = {revision_id: ref.part_id for revision_id, ref in refs.items()}
    part_of |= {best.revision_id: part_id for part_id, best in in_use.items()}
    has_moved = any(
        part_of.get(UUID(revision), UUID(part)) != UUID(part)
        for state in states.values()
        for revision, part in state.part_of.items()
    )
    # A read only has to know it to tell a merge from a split.
    merged = library.parts_merged_into(session, model_ids) if is_stored or has_moved else {}

    return _Around(
        contents=contents,
        part_of=part_of,
        in_use={part_id: best.revision_id for part_id, best in in_use.items()},
        shapes=shapes.rows_of(session, set(part_of)),
        links=links,
        merged=merged,
        now=moment_at(utc_now(), local_timezone()),
    )


def _read_links(session: Session, plate_ids: Collection[UUID]) -> dict[UUID, _Links]:
    rows = session.execute(
        select(Plate.id, ProjectObject.key, ProjectObject.revision_id, ProjectObject.fingerprint)
        .join(ProjectObject, ProjectObject.project_id == Plate.project_id)
        .where(Plate.id.in_(plate_ids), ProjectObject.revision_id.is_not(None))
    )
    links: defaultdict[UUID, dict[str, tuple[UUID, str | None]]] = defaultdict(dict)

    for plate_id, key, revision_id, fingerprint in rows:
        if revision_id is not None:
            links[plate_id][key] = (revision_id, fingerprint)

    return dict(links)

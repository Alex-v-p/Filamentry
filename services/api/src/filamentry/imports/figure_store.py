"""Keeping the events of a plate, and what they add up to.

The events are the source. Their sum is stored beside them, so that a list of hundreds of plates
needs a fixed number of queries; whether figures count is still worked out at every read.
"""

from collections import Counter
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from pydantic import TypeAdapter
from sqlalchemy import Text, cast, or_, select, update
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.core.clock import utc_now
from filamentry.core.ids import new_id
from filamentry.core.listeners import announce
from filamentry.imports import plates
from filamentry.imports.contracts import MIN_PRINT_ESTIMATE_S, PlateContent
from filamentry.imports.figures import events as event_types
from filamentry.imports.figures.events import Event, Numbered, ProjectKept
from filamentry.imports.figures.facts import Origin
from filamentry.imports.figures.fold import apply, fold, recorded
from filamentry.imports.figures.plate_state import PlateState
from filamentry.imports.models import (
    Estimate,
    Plate,
    PlateEvent,
    PlateStateRow,
    ProjectObject,
    Slice,
)

_STATE: TypeAdapter[PlateState] = TypeAdapter(PlateState)

_EVENTS: dict[str, TypeAdapter[Event]] = {
    kind.__name__: TypeAdapter(kind)
    for kind in (
        event_types.ShapeGiven,
        event_types.ContentsSet,
        event_types.PartsLinked,
        event_types.FileJoined,
        event_types.FiguresTyped,
        event_types.LastPrintRecorded,
        event_types.FiguresConfirmed,
        event_types.FiguresChosen,
        event_types.FiguresCompleted,
        event_types.RevisionInUse,
        event_types.PlateChanged,
        event_types.ShapeAnswered,
        event_types.FileGone,
        event_types.FileReadAgain,
        event_types.ProjectAnswered,
        event_types.ProjectKept,
        event_types.UnitChanged,
    )
}


@dataclass(frozen=True)
class FiguresChanged:
    """Announced after a change of what a plate holds or which figures count."""

    plate_id: UUID


def new_task() -> UUID:
    """One answer can write events of several plates; they are taken back together."""
    return new_id()


# --- Reading --------------------------------------------------------------------------------------


def read_states(session: Session, plate_ids: Collection[UUID]) -> dict[UUID, PlateState]:
    """In one query. A plate to which nothing happened yet is left out."""
    rows = session.execute(
        select(PlateStateRow.plate_id, cast(PlateStateRow.state, Text)).where(
            PlateStateRow.plate_id.in_(plate_ids)
        )
    )

    states = {plate_id: _STATE.validate_json(state) for plate_id, state in rows}

    for plate_id, state in states.items():
        if _has_short_print(state):
            states[plate_id], _ = _replay(session, plate_id)

    return states


def _has_short_print(state: PlateState) -> bool:
    """Cached states from before the minimum may still point to a short print."""
    return any(
        entry.figures.origin is Origin.LAST_PRINT
        and entry.figures.duration_s is not None
        and entry.figures.duration_s < MIN_PRINT_ESTIMATE_S
        for entry in state.sets.values()
    )


def lock_plates(session: Session, plate_ids: Collection[UUID]) -> None:
    """In ID order, so that two requests about the same plates never wait for each other."""
    session.flush()
    session.execute(
        select(Plate.id).where(Plate.id.in_(plate_ids)).order_by(Plate.id).with_for_update()
    ).all()


# --- Writing --------------------------------------------------------------------------------------


def append(
    session: Session, actor: Actor, plate_id: UUID, events: Sequence[Event], task: UUID
) -> PlateState:
    """Adds events to the plate, which the caller locked, and stores what follows from them."""
    if any(isinstance(event, ProjectKept) for event in events):
        raise ValueError("Use keep_project: this event counts from an earlier moment.")

    row = session.get(PlateStateRow, plate_id, populate_existing=True)
    state = PlateState() if row is None else _STATE.validate_python(row.state)
    number = 0 if row is None else row.last_number

    if _has_short_print(state):
        state, number = _replay(session, plate_id)

        if not events:
            _save(session, plate_id, state, number)

    if not events:
        return state

    for event in events:
        number += 1
        event = recorded(state, event)
        state = apply(state, event, number)
        kind = type(event).__name__
        session.add(
            PlateEvent(
                plate_id=plate_id,
                number=number,
                kind=kind,
                payload=_EVENTS[kind].dump_python(event, mode="json"),
                actor=actor.type.value,
                task=task,
                at=utc_now(),
            )
        )

    _save(session, plate_id, state, number)

    return state


def take_back(session: Session, plate_id: UUID, task: UUID) -> PlateState:
    """Leaves the events of one task out and works everything out again (E20)."""
    session.execute(
        update(PlateEvent)
        .where(
            PlateEvent.plate_id == plate_id, PlateEvent.task == task, PlateEvent.undone_at.is_(None)
        )
        .values(undone_at=utc_now())
    )

    return _worked_out_again(session, plate_id)


def put_back(session: Session, plate_id: UUID, task: UUID) -> PlateState:
    session.execute(
        update(PlateEvent)
        .where(PlateEvent.plate_id == plate_id, PlateEvent.task == task)
        .values(undone_at=None)
    )

    return _worked_out_again(session, plate_id)


def keep_project(
    session: Session, actor: Actor, plate_id: UUID, event: ProjectKept, task: UUID
) -> PlateState:
    """The undo of a file that became the project by itself. The file and its figures stay."""
    last_number = session.scalar(
        select(PlateStateRow.last_number).where(PlateStateRow.plate_id == plate_id)
    )
    session.add(
        PlateEvent(
            plate_id=plate_id,
            number=(last_number or 0) + 1,
            kind=ProjectKept.__name__,
            payload=_EVENTS[ProjectKept.__name__].dump_python(event, mode="json"),
            actor=actor.type.value,
            task=task,
            at=utc_now(),
        )
    )
    session.flush()

    return _worked_out_again(session, plate_id)


def _worked_out_again(session: Session, plate_id: UUID) -> PlateState:
    state, last_number = _replay(session, plate_id)
    _save(session, plate_id, state, last_number)

    return state


def _replay(session: Session, plate_id: UUID) -> tuple[PlateState, int]:
    rows = session.execute(
        select(PlateEvent.number, PlateEvent.kind, PlateEvent.payload, PlateEvent.undone_at)
        .where(PlateEvent.plate_id == plate_id)
        .order_by(PlateEvent.number)
    ).all()
    state = fold(
        Numbered(row.number, _EVENTS[row.kind].validate_python(row.payload))
        for row in rows
        if row.undone_at is None
    )
    return state, rows[-1].number if rows else 0


def state_at(session: Session, plate_id: UUID, moment: datetime) -> PlateState:
    """What the plate was at an earlier moment, without what was undone since."""
    rows = session.execute(
        select(PlateEvent.number, PlateEvent.kind, PlateEvent.payload)
        .where(
            PlateEvent.plate_id == plate_id,
            # A project that was kept counts from before it was said, as any other undo.
            or_(PlateEvent.at <= moment, PlateEvent.kind == ProjectKept.__name__),
            PlateEvent.undone_at.is_(None),
        )
        .order_by(PlateEvent.number)
    )

    return fold(
        Numbered(row.number, _EVENTS[row.kind].validate_python(row.payload)) for row in rows
    )


def has_joined(session: Session, plate_id: UUID, file: str) -> bool:
    """Whether this file was compared with the plate before; reading it twice changes nothing."""
    found = session.scalar(
        select(PlateEvent.id)
        .where(
            PlateEvent.plate_id == plate_id,
            PlateEvent.kind == event_types.FileJoined.__name__,
            PlateEvent.payload["file"].as_string() == file,
            PlateEvent.undone_at.is_(None),
        )
        .limit(1)
    )

    return found is not None


def _save(session: Session, plate_id: UUID, state: PlateState, last_number: int) -> None:
    row = session.get(PlateStateRow, plate_id)
    values = {
        "state": _STATE.dump_python(state, mode="json"),
        "last_number": last_number,
        "has_open_question": bool(state.questions),
    }

    if row is None:
        session.add(PlateStateRow(plate_id=plate_id, **values))
    else:
        for name, value in values.items():
            setattr(row, name, value)

    session.flush()
    _store_places(session, plate_id, state)
    store_what_is_on_it(session, plate_id, state)
    announce(session, FiguresChanged(plate_id))


def _store_places(session: Session, plate_id: UUID, state: PlateState) -> None:
    in_use = state.in_use()
    in_use_id = in_use.figures.id if in_use else None
    rows = session.scalars(select(Estimate).where(Estimate.plate_id == plate_id)).all()

    for row in rows:
        entry = state.sets.get(str(row.id))
        row.place = entry.place.value if entry else None

        if row.is_in_use and str(row.id) != in_use_id:
            row.is_in_use = False

    # The index allows one per plate at any moment.
    session.flush()

    for row in rows:
        if str(row.id) == in_use_id:
            row.is_in_use = True

    session.flush()
    follow_slice(session, plate_id)


def follow_slice(session: Session, plate_id: UUID) -> None:
    """The current slice is that of the figures in use.

    Without figures, or with figures that no file brought, it is the newest one.
    """
    in_use = plates.current_estimate(session, plate_id)
    slices = session.scalars(
        select(Slice).where(Slice.plate_id == plate_id).order_by(Slice.id.desc())
    ).all()
    is_from_file = in_use is not None and in_use.model_file_id is not None
    of_figures = in_use.slice_id if in_use else None
    current = (
        next((one for one in slices if one.id == of_figures), None)
        if is_from_file
        else next(iter(slices), None)
    )

    for one in slices:
        if one is not current:
            one.is_current = False

    session.flush()

    if current is not None:
        current.is_current = True
        session.flush()


def store_what_is_on_it(session: Session, plate_id: UUID, state: PlateState) -> None:
    _store_contents(session, plate_id, state)
    _store_objects(session, plate_id, state)


def _store_objects(session: Session, plate_id: UUID, state: PlateState) -> None:
    """The objects that the project has on the plate, and the ones that are no part yet."""
    here = state.project
    objects = here.file.facts.objects if here else None

    # A file that only names its objects can't be asked, so its plate keeps what was read.
    if not objects:
        return

    plate = session.get_one(Plate, plate_id)
    copies: Counter[str] = Counter()
    unassigned: Counter[str] = Counter()

    for one in objects:
        key = one.name or ""
        copies[key] += one.copies

        if one.revision is None:
            unassigned[key] += one.copies

    if state.names_all_of(copies):
        unassigned.clear()

    names = _names_of_objects(session, plate, unassigned.keys())
    plate.objects = dict(copies)
    plate.unassigned_objects = sorted(
        name for key, number in unassigned.items() for name in [names.get(key, key)] * number
    )
    session.flush()


def _names_of_objects(session: Session, plate: Plate, keys: Collection[str]) -> dict[str, str]:
    if not keys:
        return {}

    rows = session.execute(
        select(ProjectObject.key, ProjectObject.name).where(
            ProjectObject.project_id == plate.project_id, ProjectObject.key.in_(keys)
        )
    )

    return {row.key: row.name for row in rows}


def _store_contents(session: Session, plate_id: UUID, state: PlateState) -> None:
    """The plate holds the revisions in use (E9), and the copies of its project."""
    before = plates.contents_of(session, plate_id)
    wanted: Counter[UUID] = Counter()

    for one in state.contents:
        if one.revision is not None:
            wanted[UUID(one.revision)] += one.copies

    if wanted == {one.revision_id: one.copies for one in before}:
        return

    plates.set_contents(
        session,
        plate_id,
        [
            PlateContent(revision_id, copies, _channels_of(state, revision_id, before))
            for revision_id, copies in wanted.items()
        ],
    )


def _channels_of(
    state: PlateState, revision_id: UUID, before: Sequence[PlateContent]
) -> tuple[int, ...] | None:
    """Another revision of a part is printed in the same filaments, and so are the pieces of two
    parts that are one part now."""
    part = state.part_of.get(str(revision_id))
    of_part = [
        PlateContent(revision_id, one.copies, one.channels)
        for one in before
        if one.revision_id == revision_id
        or (part is not None and state.part_of.get(str(one.revision_id)) == part)
    ]
    merged = plates.merged_contents(of_part)

    return merged[0].channels if merged else None

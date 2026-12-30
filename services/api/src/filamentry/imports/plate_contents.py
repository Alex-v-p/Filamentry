"""What the owner says is on a plate, also on one from a file (D10, "Editing what is on a plate").

What was known and changes makes every set of figures be compared again (D3, E11). Filling in what
nobody knew is no change. When a part is split, its plates get the revision of their own part here.
"""

from collections import Counter, defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER, ActivityFilter, Actor
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.core.undo import UndoEffect, UndoHandler
from filamentry.imports import (
    figure_answers,
    figure_catch_up,
    figure_events,
    figure_history,
    figure_store,
    manual,
    plates,
    shapes,
)
from filamentry.imports.contracts import PlateContent
from filamentry.imports.figures.events import ContentsSet
from filamentry.imports.figures.facts import Placement, PlateObject
from filamentry.imports.grouping import name_key
from filamentry.imports.models import Plate, PlateEvent, ProjectObject, RevisionShapeRow
from filamentry.imports.objects import object_rows
from filamentry.library import service as library

UNDOABLE_ACTIONS = ("plate.changed",)


@dataclass(frozen=True)
class PartCopies:
    part_id: UUID
    copies: int


# --- Saying what is on it -------------------------------------------------------------------------


def say_contents(
    session: Session,
    actor: Actor,
    plate_id: UUID,
    version: int,
    wanted: Sequence[PartCopies],
    *,
    dismiss_unassigned: bool = False,
) -> UUID | None:
    """Everything that is on the plate. Returns the entry, None when nothing had to change."""
    plate = manual.load_plate(session, plate_id, lock=True)
    before = plates.contents_of(session, plate.id)
    contents = _in_use_of(session, plate, before, wanted)

    # The channels are not asked, so they stay with the parts that were there.
    if _copies(contents) == _copies(before) and not (
        plate.unassigned_objects and dismiss_unassigned
    ):
        return None

    plate.check_version(version)
    old, new = _in_words(session, before, plate.unassigned_objects), _in_words(session, contents)
    links = _what_the_unknown_are(session, plate, before, contents)

    if plate.unassigned_objects and not dismiss_unassigned:
        unknown = _unknown_objects(session, plate)
        missing = sum(one.copies for one in unknown) or len(plate.unassigned_objects)
        added = sum(_copies(contents).values()) - sum(_copies(before).values())
        if added < missing:
            raise InvalidInputError(
                "Include the unrecognised pieces in the counts, or keep the current counts.",
                code="pieces_missing",
            )

    if links is None:
        figure_events.change_contents(session, actor, plate, contents)
    else:
        _fill_in(session, actor, plate, before, contents, links)

    task = _task_of_last_contents(session, plate.id)
    figure_history.record_plate_copies(session, actor, plate, old, new, task)

    # The owner named all of it, so no object is left that nobody knows.
    plate.unassigned_objects = []
    plate.updated_at = utc_now()
    session.flush()

    return _newest_entry(session, plate.id)


def _copies(contents: Sequence[PlateContent]) -> dict[UUID, int]:
    return {one.revision_id: one.copies for one in contents}


def _in_use_of(
    session: Session, plate: Plate, before: Sequence[PlateContent], wanted: Sequence[PartCopies]
) -> list[PlateContent]:
    """Parts of other models can share the plate, but only the ones that are there already.

    A part that was removed, or that has no revision to print any more, can stay on its plate too.
    """
    if not wanted:
        raise InvalidInputError("Put at least one piece on the plate.")

    if len({one.part_id for one in wanted}) != len(wanted):
        raise InvalidInputError("The same part is listed twice.", code="duplicate_part")

    if any(one.copies < 1 for one in wanted):
        raise InvalidInputError("A plate prints at least one copy of each part.")

    refs = library.revision_refs(session, [one.revision_id for one in before])
    model_ids = {plate.model_id, *(ref.model_id for ref in refs.values())}
    parts = {
        part.part_id: part
        for of_model in library.parts_of_models(session, model_ids).values()
        for part in of_model
    }
    on_plate: defaultdict[UUID, list[PlateContent]] = defaultdict(list)

    for line in before:
        if line.revision_id in refs:
            on_plate[refs[line.revision_id].part_id].append(line)

    contents: list[PlateContent] = []

    for one in wanted:
        part = parts.get(one.part_id)
        there = on_plate[one.part_id]

        if there and (part is None or part.best_revision is None):
            contents += _kept(there, one.copies)
            continue

        if part is None:
            raise InvalidInputError("One of these parts is not a part of this model.")

        if part.best_revision is None:
            raise ConflictError("This part has no revision to print yet.", code="no_revision")

        contents.append(
            PlateContent(
                part.best_revision.revision_id, one.copies, there[-1].channels if there else None
            )
        )

    return plates.merged_contents(contents)


def _kept(lines: Sequence[PlateContent], copies: int) -> list[PlateContent]:
    """With the revisions that are there: nothing else says which one is printed."""
    if sum(line.copies for line in lines) == copies:
        return list(lines)

    return [replace(lines[0], copies=copies)]


def _in_words(
    session: Session, contents: Sequence[PlateContent], unknown: Sequence[str] = ()
) -> str:
    """``1 × Frame and 2 × Rail``, or ``1 × Frame and 1 piece not recognised``."""
    refs = library.revision_refs(session, [one.revision_id for one in contents])
    named = sorted(
        (refs[one.revision_id].part_name or refs[one.revision_id].model_name, one.copies)
        for one in contents
        if one.revision_id in refs
    )

    words = [f"{copies} × {name}" for name, copies in named]

    if words and unknown:
        pieces = "piece" if len(unknown) == 1 else "pieces"
        words.append(f"{len(unknown)} {pieces} not recognised")

    return " and ".join(words) or "not set"


def _task_of_last_contents(session: Session, plate_id: UUID) -> UUID:
    return session.scalars(
        select(PlateEvent.task)
        .where(PlateEvent.plate_id == plate_id, PlateEvent.kind == ContentsSet.__name__)
        .order_by(PlateEvent.number.desc())
        .limit(1)
    ).one()


def _newest_entry(session: Session, plate_id: UUID) -> UUID | None:
    entries, _ = activity.list_events(session, ActivityFilter(item_ids=(plate_id,)), limit=1)

    return entries[0].id if entries else None


# --- Filling in what nobody knew ------------------------------------------------------------------


@dataclass(frozen=True)
class _Unknown:
    """An object on the plate that is no part yet."""

    key: str
    name: str
    copies: int


def _what_the_unknown_are(
    session: Session, plate: Plate, before: Sequence[PlateContent], wanted: Sequence[PlateContent]
) -> dict[str, tuple[UUID, int]] | None:
    """The revision and copies of each unknown object, by its key, when that is all that the owner
    filled in; none of them when the numbers don't fit these objects. None: something else
    changed too."""
    if not plate.unassigned_objects:
        return None

    added = Counter(_copies(wanted))
    added.subtract(_copies(before))

    if any(copies < 0 for copies in added.values()):
        return None

    added = +added

    # Nothing of what was unknown is a part.
    if not added:
        return {}

    refs = library.revision_refs(session, list(added))
    names = {name_key(refs[one].part_name or refs[one].model_name): one for one in added}
    links: dict[str, tuple[UUID, int]] = {}
    unknown = _unknown_objects(session, plate)

    # Which of several objects is which part is only told apart by its name. Else the largest number
    # goes first, to the part with the most pieces left; the totals are what the owner said.
    for one in sorted(unknown, key=lambda one: (name_key(one.name) not in names, -one.copies)):
        revision_id = names.get(name_key(one.name))

        if revision_id is None or added[revision_id] < one.copies:
            revision_id = max(added, key=lambda each: (added[each], each))

        if added[revision_id] < one.copies:
            return {}

        added[revision_id] -= one.copies
        links[one.key] = (revision_id, one.copies)

    return {} if +added else links


def _unknown_objects(session: Session, plate: Plate) -> list[_Unknown]:
    rows = object_rows(session, plate.project_id) if plate.project_id else {}
    known = _objects_of_project(session, plate.id)
    copies: Counter[str] = Counter()

    if known:
        for one in known:
            if one.revision is None:
                copies[one.name or ""] += one.copies
    else:
        copies.update(
            {
                key: number
                for key, number in plate.objects.items()
                if key not in rows or rows[key].revision_id is None
            }
        )

    return [
        _Unknown(key, rows[key].name if key in rows else key, number)
        for key, number in copies.items()
    ]


def _objects_of_project(session: Session, plate_id: UUID) -> tuple[PlateObject, ...]:
    """Empty for a plate without a file that has its shapes. That one can't be asked again."""
    state = figure_store.read_states(session, [plate_id]).get(plate_id)
    here = state.project if state else None

    return (here.file.facts.objects if here else None) or ()


def _fill_in(
    session: Session,
    actor: Actor,
    plate: Plate,
    before: Sequence[PlateContent],
    contents: Sequence[PlateContent],
    links: Mapping[str, tuple[UUID, int]],
) -> None:
    """E11 for what was never known: it is filled in for the plate and for its figures, so nothing
    changes. The objects get their part here on this plate only, and with this event."""
    task = figure_store.new_task()
    figure_catch_up.catch_up(
        session, [plate.id], revision_ids=[one.revision_id for one in contents]
    )
    refs = library.revision_refs(session, [one.revision_id for one in contents])

    def placed(revision_id: UUID, copies: int, key: str | None = None) -> PlateObject:
        part_id = refs[revision_id].part_id

        return PlateObject(
            (Placement(copies),), part=str(part_id), revision=str(revision_id), name=key
        )

    objects = (
        *(placed(one.revision_id, one.copies) for one in (before if links else contents)),
        *(placed(revision_id, copies, key) for key, (revision_id, copies) in links.items()),
    )
    event = ContentsSet(
        objects,
        figure_events.local_moment(utc_now()),
        is_entered=True,
        named_objects=dict(plate.objects) or None,
    )
    plates.set_contents(session, plate.id, contents)
    figure_store.append(session, actor, plate.id, [event], task)
    figure_catch_up.catch_up(session, [plate.id])


def _settle_unknown_objects(session: Session, plate_id: UUID) -> None:
    """After an undo: what the owner no longer names is "not recognised" again."""
    plate = session.get(Plate, plate_id)

    # A project with its shapes has them worked out with the rest.
    if plate is None or _objects_of_project(session, plate_id):
        return

    is_named = session.scalar(
        select(PlateEvent.id)
        .where(
            PlateEvent.plate_id == plate_id,
            PlateEvent.kind == ContentsSet.__name__,
            PlateEvent.payload["is_entered"].as_boolean(),
            PlateEvent.undone_at.is_(None),
        )
        .limit(1)
    )
    unknown = [] if is_named else _unknown_objects(session, plate)
    plate.unassigned_objects = sorted(name for one in unknown for name in [one.name] * one.copies)
    session.flush()


# --- Undo -----------------------------------------------------------------------------------------


def _undo(session: Session, actor: Actor, event_id: UUID) -> UndoEffect:
    undone = activity.get_event(session, event_id)
    changes = {
        field: {**values, "from": values["to"], "to": values["from"]}
        for field, values in undone.changes.items()
    }

    undone_id = figure_answers.undo_event(session, actor, event_id)

    if undone.target_id is not None:
        _settle_unknown_objects(session, undone.target_id)

    return UndoEffect(undone_id, changes)


def _preview(session: Session, event_id: UUID) -> UndoEffect:
    """The undo itself, taken back, so it can't say something else than the undo."""
    savepoint = session.begin_nested()

    try:
        effect = _undo(session, OWNER, event_id)
    finally:
        savepoint.rollback()

    return UndoEffect(None, effect.changes)


UNDO_HANDLER = UndoHandler(preview=_preview, undo=_undo)


# --- Splitting a part over its plates -------------------------------------------------------------


def refuse_shared_objects(
    session: Session, plate_ids: Collection[UUID], revision_ids: Collection[UUID]
) -> None:
    """A file can place one object on several plates, and an object is one part. Then its plates
    can't become parts of their own."""
    seen: set[tuple[UUID, str]] = set()

    for plate in _in_order(session, plate_ids):
        for key in _keys_on(session, plate, revision_ids):
            if plate.project_id is None:
                continue

            if (plate.project_id, key) in seen:
                raise ConflictError(
                    "These plates print the same object of the file, so they stay one part.",
                    code="same_object",
                )

            seen.add((plate.project_id, key))


def give_own_revisions(
    session: Session, old_revision_id: UUID, new_revisions: Mapping[UUID, UUID]
) -> None:
    """After a split: each of these plates prints the revision of its own part, a copy of the old
    one. The shape is the same, so nothing about the plate or its figures changes."""
    for revision_id in new_revisions.values():
        _copy_shapes(session, old_revision_id, revision_id)

    figure_store.lock_plates(session, new_revisions.keys())

    for plate in _in_order(session, new_revisions.keys()):
        new_id = new_revisions[plate.id]

        for key, row in _keys_on(session, plate, [old_revision_id]).items():
            assert row.key == key  # noqa: S101 - the rows are kept by their key
            row.revision_id = new_id

        session.flush()
        plates.set_contents(
            session,
            plate.id,
            [
                PlateContent(new_id, one.copies, one.channels)
                if one.revision_id == old_revision_id
                else one
                for one in plates.contents_of(session, plate.id)
            ],
        )

    figure_catch_up.catch_up(session, new_revisions.keys())


def _in_order(session: Session, plate_ids: Collection[UUID]) -> list[Plate]:
    return list(
        session.scalars(
            select(Plate).where(Plate.id.in_(plate_ids)).order_by(Plate.position, Plate.id)
        )
    )


def _keys_on(
    session: Session, plate: Plate, revision_ids: Collection[UUID]
) -> dict[str, ProjectObject]:
    """The objects of its file on this plate that are one of these revisions."""
    if plate.project_id is None:
        return {}

    return {
        key: row
        for key, row in object_rows(session, plate.project_id).items()
        if key in plate.objects and row.revision_id in revision_ids
    }


def _copy_shapes(session: Session, old_id: UUID, new_id: UUID) -> None:
    for row in shapes.rows_of(session, [old_id]).get(old_id, []):
        session.add(
            RevisionShapeRow(
                revision_id=new_id,
                model_file_id=row.model_file_id,
                shapes=row.shapes,
                batch_id=row.batch_id,
                added_at=row.added_at,
                has_save_date=row.has_save_date,
                is_accepted_beside=row.is_accepted_beside,
                gone_at=row.gone_at,
            )
        )

    session.flush()

"""The shape of a revision: which files hold it, and when two shapes are the same."""

from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import replace
from uuid import UUID

from pydantic import TypeAdapter
from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from filamentry.core.clock import local_timezone, utc_now
from filamentry.core.ids import new_id
from filamentry.imports import figure_facts, figure_unit_queue
from filamentry.imports.contracts import ShapeRef
from filamentry.imports.figure_facts import JoiningFile
from filamentry.imports.figures.events import Event, FileGone, Numbered, ShapeGiven
from filamentry.imports.figures.facts import PlateFacts, PlateObject
from filamentry.imports.figures.fold import fold
from filamentry.imports.figures.plate_state import RevisionShape, RevisionShapes
from filamentry.imports.figures.which_project import Gone
from filamentry.imports.models import ImportRecord, RevisionShapeRow, Shape

_SHAPES: TypeAdapter[tuple[PlateObject, ...]] = TypeAdapter(tuple[PlateObject, ...])

type _Rows = dict[UUID, list[RevisionShapeRow]]

# --- Equal shapes ---------------------------------------------------------------------------------


def same_shape(session: Session, first: str, second: str) -> bool:
    """Equal fingerprints, or found to be the same by an exact comparison (``Shape.same_as``)."""
    if first == second:
        return True

    roots = _roots(session, {first, second})

    return roots.get(first, first) == roots.get(second, second)


def _roots(session: Session, fingerprints: Collection[str]) -> dict[str, str]:
    rows = session.execute(
        select(Shape.fingerprint, Shape.same_as).where(
            Shape.fingerprint.in_(fingerprints), Shape.same_as.is_not(None)
        )
    )

    return {row.fingerprint: row.same_as for row in rows if row.same_as is not None}


def with_known_shapes(session: Session, facts: PlateFacts) -> PlateFacts:
    """Every shape that equals an earlier one under the fingerprint of that one."""
    if not facts.objects:
        return facts

    return replace(facts, objects=under_known_names(session, facts.objects))


def under_known_names(session: Session, objects: Sequence[PlateObject]) -> tuple[PlateObject, ...]:
    roots = _roots(session, {one.shape for one in objects if one.shape})

    return tuple(
        replace(one, shape=roots.get(one.shape, one.shape)) if one.shape else one for one in objects
    )


# --- The files of a revision ----------------------------------------------------------------------


def register(
    session: Session,
    revision_id: UUID,
    model_file_id: UUID,
    found: Sequence[PlateObject],
    *,
    batch_id: UUID | None = None,
    has_save_date: bool = False,
    is_accepted_beside: bool = False,
    comes_back: bool = False,
) -> None:
    """Notes that this file holds these shapes for the revision. A repeat changes nothing.

    ``comes_back``: the file is with the revision now, also when it had left it before.
    """
    known = under_known_names(session, found)

    for fingerprint in {one.shape for one in known if one.shape}:
        session.execute(
            insert(Shape).values(fingerprint=fingerprint, same_as=None).on_conflict_do_nothing()
        )

    session.execute(
        insert(RevisionShapeRow)
        .values(
            id=new_id(),
            revision_id=revision_id,
            model_file_id=model_file_id,
            shapes=_SHAPES.dump_python(known, mode="json"),
            batch_id=batch_id,
            added_at=utc_now(),
            has_save_date=has_save_date,
            is_accepted_beside=is_accepted_beside,
            gone_at=None,
        )
        .on_conflict_do_nothing()
    )

    if comes_back:
        set_gone(session, model_file_id, [revision_id], is_gone=False)


def note_file(
    session: Session,
    file: JoiningFile,
    *,
    accepted_part_ids: Collection[UUID] = (),
    reshaped_revision_id: UUID | None = None,
    comes_back: bool = False,
) -> None:
    """Notes the shapes of a file with the revisions that its objects are.

    A revision without a shape gets this one. Another shape than the revision has is only noted
    when the owner accepted it ("sliced again"): a file never changes a shape by itself (E14).
    ``reshaped_revision_id``: the owner added the file to this revision, which has its shape from
    now on (E22).
    """
    if not figure_facts.holds_shape(file.parsed):
        return

    objects = {
        entry.key: figure_facts.shape_of_object(entry, unread_in=file.unread_in)
        for entry in file.parsed.objects
    }
    linked = _objects_by_revision(file, objects)
    known = of_revisions(session, linked)
    has_save_date = file.parsed.saved_at is not None

    for revision_id, found in linked.items():
        shapes = known.get(revision_id)
        current = shapes.current if shapes else None
        holds_it = current is None or all(
            current.holds(one, shapes.accepted if shapes else frozenset())
            for one in under_known_names(session, found)
        )
        is_accepted = file.part_of.get(str(revision_id)) in {str(one) for one in accepted_part_ids}

        is_reshaped = revision_id == reshaped_revision_id

        if holds_it or is_accepted or is_reshaped:
            register(
                session,
                revision_id,
                file.model_file_id,
                found,
                batch_id=file.batch_id,
                has_save_date=has_save_date,
                is_accepted_beside=not holds_it and not is_reshaped,
                comes_back=comes_back or is_reshaped,
            )

    if figure_unit_queue.names_no_unit(file.parsed):
        # It was read as mm, and the owner can have said another unit for the revision before.
        figure_unit_queue.read_in_unit_later(session, linked, only_with_unit=True)


def _objects_by_revision(
    file: JoiningFile, objects: Mapping[str, PlateObject]
) -> dict[UUID, list[PlateObject]]:
    found: defaultdict[UUID, list[PlateObject]] = defaultdict(list)

    for key, link in file.links.items():
        if key in objects:
            found[UUID(link.revision)].append(objects[key])

    return found


def giving_file(session: Session, revision_id: UUID) -> UUID | None:
    """The file that gave the revision its shape. None: it has no shape, or that file is gone."""
    shapes = of_revisions(session, [revision_id]).get(revision_id)
    current = shapes.current if shapes else None
    file = current.source.file if current else None

    return (
        UUID(file) if current is not None and file is not None and file in current.files else None
    )


def set_in_unit(
    session: Session, revision_id: UUID, model_file_id: UUID, found: Sequence[PlateObject]
) -> None:
    """The file that gave the shape, as it is in another unit (E23)."""
    known = of_revisions(session, [revision_id]).get(revision_id)

    if known is None:
        return

    all_rows = _all_rows_of(session, [revision_id]).get(revision_id, [])
    rows = [row for row in all_rows if not row.is_accepted_beside]
    after = known.in_another_unit(str(model_file_id), tuple(found))
    _set_accepted_of_size(
        session, [row for row in all_rows if row.is_accepted_beside], known.current, after.current
    )

    for row in rows:
        if row.model_file_id == model_file_id:
            row.shapes = _SHAPES.dump_python(tuple(found), mode="json")

    session.flush()
    _put_in_order(session, rows, after)


def _set_accepted_of_size(
    session: Session,
    accepted_rows: Sequence[RevisionShapeRow],
    before: RevisionShape | None,
    after: RevisionShape | None,
) -> None:
    """An accepted shape is a shape of the size that the revision had (as ``accepted_before`` of
    ``RevisionShapes``). It waits under that size, and counts again when the size comes back."""
    if before is None or after is None or before.key == after.key:
        return

    waits_for = {row.id: _size_waited_for(row) for row in accepted_rows}
    roots = _roots(session, {after.key, *(size for size in waits_for.values() if size)})
    size_now = roots.get(after.key, after.key)

    for row in accepted_rows:
        size = waits_for[row.id]

        if size is None:
            _wait_for_size(row, before.key)
        elif roots.get(size, size) == size_now:
            _wait_for_size(row, None)


def _size_waited_for(row: RevisionShapeRow) -> str | None:
    """The key of the shape that the revision had when this one was accepted, if it has another
    size now. It stands in the ``accepted`` of the stored objects, which is empty otherwise."""
    return next((size for one in _objects_in(row) for size in one.accepted), None)


def _wait_for_size(row: RevisionShapeRow, size: str | None) -> None:
    accepted = frozenset({size} if size else ())
    objects = tuple(replace(one, accepted=accepted) for one in _objects_in(row))
    row.shapes = _SHAPES.dump_python(objects, mode="json")


def _objects_in(row: RevisionShapeRow) -> tuple[PlateObject, ...]:
    return _SHAPES.validate_python(row.shapes)


def _put_in_order(
    session: Session, rows: Sequence[RevisionShapeRow], shapes: RevisionShapes
) -> None:
    """The order of the rows says which shape counts and which file gave it, so the files of the
    shape that counts now go last, the one that gave it before the others."""

    def place(row: RevisionShapeRow) -> tuple[int, bool]:
        file = str(row.model_file_id)

        for index, one in enumerate(shapes.known):
            if file in one.files:
                return index, one.source.file != file

        return -1, False

    ordered = sorted(rows, key=place)

    if ordered == list(rows):
        return

    for row in ordered:
        session.execute(
            update(RevisionShapeRow)
            .where(RevisionShapeRow.id == row.id)
            .values(id=new_id())
            .execution_options(synchronize_session=False)
        )

    for row in rows:
        session.expunge(row)


def mark_gone(session: Session, model_file_id: UUID) -> list[UUID]:
    """Returns the revisions that the file was with until now."""
    left = [
        revision_id
        for revision_id, is_gone in revisions_of_file(session, model_file_id).items()
        if not is_gone
    ]
    set_gone(session, model_file_id, left, is_gone=True)

    return left


def revisions_of_file(session: Session, model_file_id: UUID) -> dict[UUID, bool]:
    """Every revision that the file is or was with, and whether it left it."""
    rows = session.execute(
        select(RevisionShapeRow.revision_id, RevisionShapeRow.gone_at)
        .where(RevisionShapeRow.model_file_id == model_file_id)
        .order_by(RevisionShapeRow.id)
    )

    return {row.revision_id: row.gone_at is not None for row in rows}


def set_gone(
    session: Session, model_file_id: UUID, revision_ids: Collection[UUID], *, is_gone: bool
) -> None:
    session.execute(
        update(RevisionShapeRow)
        .where(
            RevisionShapeRow.model_file_id == model_file_id,
            RevisionShapeRow.revision_id.in_(revision_ids),
            RevisionShapeRow.gone_at.is_(None)
            if is_gone
            else RevisionShapeRow.gone_at.is_not(None),
        )
        .values(gone_at=utc_now() if is_gone else None)
    )


def forget(session: Session, model_file_id: UUID, revision_ids: Collection[UUID]) -> None:
    """The file never was with these revisions, for the undo of a move."""
    session.execute(
        delete(RevisionShapeRow).where(
            RevisionShapeRow.model_file_id == model_file_id,
            RevisionShapeRow.revision_id.in_(revision_ids),
        )
    )


def rows_of(session: Session, revision_ids: Collection[UUID]) -> _Rows:
    """Per revision, in the order in which the files came. Without the shapes that were accepted
    for a size that the revision doesn't have now (E23)."""
    return {
        revision_id: [row for row in rows if not (row.is_accepted_beside and _size_waited_for(row))]
        for revision_id, rows in _all_rows_of(session, revision_ids).items()
    }


def _all_rows_of(session: Session, revision_ids: Collection[UUID]) -> _Rows:
    by_revision: defaultdict[UUID, list[RevisionShapeRow]] = defaultdict(list)

    for row in session.scalars(
        select(RevisionShapeRow)
        .where(RevisionShapeRow.revision_id.in_(revision_ids))
        .order_by(RevisionShapeRow.id)
    ):
        by_revision[row.revision_id].append(row)

    return by_revision


def events_of(
    rows: Sequence[RevisionShapeRow],
    revision_id: UUID,
    part_id: UUID,
    known: RevisionShapes | None,
) -> list[Event]:
    """What a plate has to be told about the files of one revision.

    ``known``: what the plate knows of that revision. A file that comes back is told again, and
    one that left takes only its shape here along.
    """
    events: list[Event] = []
    known = known or RevisionShapes(str(part_id))
    files_there = known.files

    for row in rows:
        given = ShapeGiven(
            revision=str(row.revision_id),
            part=str(part_id),
            shapes=tuple(
                replace(one, part=str(part_id), revision=str(row.revision_id))
                for one in _objects_in(row)
            ),
            file=str(row.model_file_id),
            added_at=figure_facts.moment_at(row.added_at, local_timezone()),
            drop=str(row.batch_id) if row.batch_id else None,
            has_save_date=row.has_save_date,
            is_accepted_beside=row.is_accepted_beside,
        )

        is_told = given.key in known.given

        # An accepted shape stays accepted, whatever happens to its file.
        if row.is_accepted_beside:
            events += [] if is_told else [given]
            continue

        is_there = given.file in files_there

        if not is_told or (row.gone_at is None and not is_there):
            events.append(given)

        if row.gone_at is not None and (is_there or not is_told):
            events.append(FileGone(given.file, Gone.DELETED, given.revision))

    # The move that brought these was undone.
    noted = {str(row.model_file_id) for row in rows}
    events += [
        FileGone(file, Gone.DELETED, str(revision_id)) for file in sorted(files_there - noted)
    ]

    return events


def of_revisions(session: Session, revision_ids: Collection[UUID]) -> dict[UUID, RevisionShapes]:
    """The present shape of each revision that has one."""
    found = {}

    for revision_id, rows in rows_of(session, revision_ids).items():
        events = events_of(rows, revision_id, revision_id, None)
        state = fold(Numbered(number, event) for number, event in enumerate(events, start=1))
        shapes = state.revisions.get(str(revision_id))

        if shapes is not None and shapes.current is not None:
            found[revision_id] = shapes

    return found


def shapes_of(session: Session, revision_ids: Collection[UUID]) -> dict[UUID, ShapeRef]:
    """For merging parts and for the 3D view. A revision without a shape is left out.

    An STL without a unit that gave the shape goes last, as the newest does otherwise: its unit is
    the owner's to say, also when a file with the same shape and a unit came after it (E23).
    """
    refs = {}
    found = of_revisions(session, revision_ids)
    without_unit = _without_unit(session, [one.current for one in found.values() if one.current])

    for revision_id, shapes in found.items():
        current = shapes.current

        if current is not None:
            gave_it = current.source.file if current.source.file in without_unit else None
            refs[revision_id] = ShapeRef(
                fingerprints=tuple(sorted(one.shape for one in current.shapes if one.shape)),
                model_file_ids=tuple(
                    UUID(file)
                    for file in sorted(current.files, key=lambda one: (one == gave_it, one))
                ),
                was_read=all(one.shape is not None for one in current.shapes),
                is_file_gone=shapes.is_file_gone,
            )

    return refs


def _without_unit(session: Session, found: Sequence[RevisionShape]) -> set[str]:
    """The files that gave these shapes and name no unit, where another file has the shape too."""
    file_ids = [UUID(one.source.file) for one in found if one.source.file and len(one.files) > 1]

    if not file_ids:
        return set()

    geometry = ImportRecord.found["geometry"]
    rows = session.scalars(
        select(ImportRecord.model_file_id).where(
            ImportRecord.model_file_id.in_(file_ids),
            geometry["triangle_count"].as_string().is_not(None),
            geometry["unit"].as_string().is_(None),
        )
    )

    return {str(one) for one in rows}


def shape_file(session: Session, revision_id: UUID) -> UUID | None:
    """The file with the shape of the revision that its 3D view and size come from."""
    ref = shapes_of(session, [revision_id]).get(revision_id)

    return ref.model_file_ids[-1] if ref and ref.model_file_ids else None

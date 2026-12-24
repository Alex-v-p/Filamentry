"""The shape of a revision: which files hold it, and when two shapes are the same."""

from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import replace
from uuid import UUID

from pydantic import TypeAdapter
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from filamentry.core.clock import local_timezone, utc_now
from filamentry.core.ids import new_id
from filamentry.imports import figure_facts
from filamentry.imports.contracts import ShapeRef
from filamentry.imports.figure_facts import JoiningFile
from filamentry.imports.figures.events import Event, FileGone, Numbered, ShapeGiven
from filamentry.imports.figures.facts import PlateFacts, PlateObject
from filamentry.imports.figures.fold import fold
from filamentry.imports.figures.plate_state import RevisionShapes
from filamentry.imports.figures.which_project import Gone
from filamentry.imports.models import RevisionShapeRow, Shape

_SHAPES: TypeAdapter[tuple[PlateObject, ...]] = TypeAdapter(tuple[PlateObject, ...])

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

    return replace(facts, objects=_under_known_names(session, facts.objects))


def _under_known_names(session: Session, objects: Sequence[PlateObject]) -> tuple[PlateObject, ...]:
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
) -> None:
    """Notes that this file holds these shapes for the revision. A repeat changes nothing."""
    known = _under_known_names(session, found)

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


def note_file(
    session: Session, file: JoiningFile, *, accepted_part_ids: Collection[UUID] = ()
) -> None:
    """Notes the shapes of a file with the revisions that its objects are.

    A revision without a shape gets this one. Another shape than the revision has is only noted
    when the owner accepted it ("sliced again"): a file never changes a shape by itself (E14).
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
            for one in _under_known_names(session, found)
        )
        is_accepted = file.part_of.get(str(revision_id)) in {str(one) for one in accepted_part_ids}

        if holds_it or is_accepted:
            register(
                session,
                revision_id,
                file.model_file_id,
                found,
                batch_id=file.batch_id,
                has_save_date=has_save_date,
                is_accepted_beside=not holds_it,
            )


def _objects_by_revision(
    file: JoiningFile, objects: Mapping[str, PlateObject]
) -> dict[UUID, list[PlateObject]]:
    found: defaultdict[UUID, list[PlateObject]] = defaultdict(list)

    for key, link in file.links.items():
        if key in objects:
            found[UUID(link.revision)].append(objects[key])

    return found


def replace_shapes(
    session: Session, revision_id: UUID, model_file_id: UUID, found: Sequence[PlateObject]
) -> None:
    """The same file in another unit (E23)."""
    session.execute(
        update(RevisionShapeRow)
        .where(
            RevisionShapeRow.revision_id == revision_id,
            RevisionShapeRow.model_file_id == model_file_id,
        )
        .values(shapes=_SHAPES.dump_python(tuple(found), mode="json"))
    )


def mark_gone(session: Session, model_file_id: UUID) -> None:
    session.execute(
        update(RevisionShapeRow)
        .where(RevisionShapeRow.model_file_id == model_file_id, RevisionShapeRow.gone_at.is_(None))
        .values(gone_at=utc_now())
    )


def rows_of(session: Session, revision_ids: Collection[UUID]) -> dict[UUID, list[RevisionShapeRow]]:
    """Per revision, in the order in which the files came."""
    by_revision: defaultdict[UUID, list[RevisionShapeRow]] = defaultdict(list)

    for row in session.scalars(
        select(RevisionShapeRow)
        .where(RevisionShapeRow.revision_id.in_(revision_ids))
        .order_by(RevisionShapeRow.id)
    ):
        by_revision[row.revision_id].append(row)

    return by_revision


def events_of(
    rows: Sequence[RevisionShapeRow], part_id: UUID, known: Collection[str]
) -> list[Event]:
    """What a plate has to be told about these files. ``known``: the keys of what it was told."""
    events: list[Event] = []

    for row in rows:
        given = ShapeGiven(
            revision=str(row.revision_id),
            part=str(part_id),
            shapes=tuple(
                replace(one, part=str(part_id), revision=str(row.revision_id))
                for one in _SHAPES.validate_python(row.shapes)
            ),
            file=str(row.model_file_id),
            added_at=figure_facts.moment_at(row.added_at, local_timezone()),
            drop=str(row.batch_id) if row.batch_id else None,
            has_save_date=row.has_save_date,
            is_accepted_beside=row.is_accepted_beside,
        )

        if given.key in known:
            continue

        events.append(given)

        if row.gone_at is not None:
            events.append(FileGone(given.file, Gone.DELETED))

    return events


def of_revisions(session: Session, revision_ids: Collection[UUID]) -> dict[UUID, RevisionShapes]:
    """The present shape of each revision that has one."""
    found = {}

    for revision_id, rows in rows_of(session, revision_ids).items():
        events = events_of(rows, revision_id, ())
        state = fold(Numbered(number, event) for number, event in enumerate(events, start=1))
        shapes = state.revisions.get(str(revision_id))

        if shapes is not None and shapes.current is not None:
            found[revision_id] = shapes

    return found


def shapes_of(session: Session, revision_ids: Collection[UUID]) -> dict[UUID, ShapeRef]:
    """For merging parts and for the 3D view. A revision without a shape is left out."""
    refs = {}

    for revision_id, shapes in of_revisions(session, revision_ids).items():
        current = shapes.current

        if current is not None:
            refs[revision_id] = ShapeRef(
                fingerprints=tuple(sorted(one.shape for one in current.shapes if one.shape)),
                model_file_ids=tuple(sorted(UUID(file) for file in current.files)),
                was_read=all(one.shape is not None for one in current.shapes),
                is_file_gone=shapes.is_file_gone,
            )

    return refs


def shape_file(session: Session, revision_id: UUID) -> UUID | None:
    """The newest file with the shape of the revision, which its 3D view and size come from."""
    ref = shapes_of(session, [revision_id]).get(revision_id)

    return ref.model_file_ids[-1] if ref and ref.model_file_ids else None

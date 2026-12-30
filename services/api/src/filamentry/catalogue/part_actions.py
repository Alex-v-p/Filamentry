"""Editing the parts of a model (D10): what needs the shapes, the plates or the prints as well.

The library keeps the parts. It may not ask the imports for shapes or the printer for prints, so
that is gathered here and handed to it.
"""

from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.core.errors import ConflictError, InvalidInputError, NotFoundError
from filamentry.imports import service as imports
from filamentry.library import service as library
from filamentry.library.contracts import PartInfo
from filamentry.printer import service as printer
from filamentry.printer.pieces_later import FilledContents


@dataclass(frozen=True)
class PartsChange:
    model_id: UUID
    # None: nothing had to change.
    event_id: UUID | None


def tell_open_builds(
    session: Session, model_id: UUID, part_ids: Collection[UUID], event_id: UUID | None
) -> None:
    """The one place where an edit of parts reaches the builds that are open.

    The planner joins here: one call per part, in this transaction, with the entry of the edit, so
    that a build it completes is finished by it and opened again by its undo.
    """


# --- Editing --------------------------------------------------------------------------------------


def save_parts(
    session: Session, actor: Actor, model_id: UUID, edits: Sequence[library.PartEdit]
) -> PartsChange:
    """ "Edit parts": all of it or nothing."""
    saved = library.save_parts(
        session, actor, model_id, edits, shapes=_shapes_of(session, model_id)
    )
    tell_open_builds(session, model_id, saved.changed_part_ids, saved.event_id)

    return PartsChange(model_id, saved.event_id)


def _shapes_of(session: Session, model_id: UUID) -> Mapping[UUID, tuple[str, ...]]:
    """Of every revision: those with the same shape become one when their parts are merged."""
    revision_ids = [
        ref.revision_id
        for part in library.model_context(session, model_id).parts
        for revision in part.revisions
        for ref in revision.refs
    ]

    return imports.shape_keys(session, revision_ids)


def merge(session: Session, actor: Actor, part_id: UUID, into_part_id: UUID) -> PartsChange:
    model_id, _ = _part(session, into_part_id)
    event_id = library.merge_parts(
        session, actor, part_id, into_part_id, shapes=_shapes_of(session, model_id)
    )
    tell_open_builds(session, model_id, [part_id, into_part_id], event_id)

    return PartsChange(model_id, event_id)


def _part(session: Session, part_id: UUID) -> tuple[UUID, PartInfo]:
    model_id = library.model_of_part(session, part_id)
    part = next(
        (one for one in library.parts_of(session, model_id) if one.part_id == part_id), None
    )

    if part is None:
        raise NotFoundError("This part was removed.")

    return model_id, part


# --- Splitting ------------------------------------------------------------------------------------


def split(session: Session, actor: Actor, part_id: UUID) -> PartsChange:
    """One part per plate, each with the copies that its plate prints."""
    model_id, part = _part(session, part_id)
    library.lock_models_of_prints(session, model_ids=[model_id])
    # From here on no print can start with this part, until this is saved.
    printer.hold_running_contents(session)

    if part.best_revision is None:
        raise ConflictError("This part has no revision yet.", code="no_revision")

    revision_id = part.best_revision.revision_id
    copies = [
        (plate, content.copies)
        for plate in imports.plates_for_model(session, model_id)
        for content in plate.contents
        if content.revision_id == revision_id
    ]
    plate_ids = [plate.plate_id for plate, _ in copies]

    if len(copies) < 2:
        raise ConflictError("It's on one plate only.", code="one_plate")

    library.check_not_printed(session, part_id)

    if printer.was_printed(session, _revisions_of(session, model_id, part_id)):
        raise library.already_printed()

    imports.refuse_shared_objects(session, plate_ids, [revision_id])
    name = part.name or library.model_context(session, model_id).name
    done = library.split_by_plate(
        session,
        actor,
        part_id,
        [
            library.PartOfPlate(f"{name} {plate.slicer_plate_id}", number)
            for plate, number in copies
        ],
    )
    # The first plate keeps the part itself, so there is nothing to link.
    new_revisions = dict(zip(plate_ids[1:], done.revision_ids[1:], strict=True))
    imports.give_own_revisions(session, revision_id, new_revisions)
    tell_open_builds(session, model_id, done.part_ids, done.event_id)

    return PartsChange(model_id, done.event_id)


def _revisions_of(session: Session, model_id: UUID, part_id: UUID) -> list[UUID]:
    return [
        ref.revision_id
        for part in library.model_context(session, model_id).parts
        if part.part_id == part_id
        for revision in part.revisions
        for ref in revision.refs
    ]


# --- What is on a plate ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ContentsSaid:
    # None: the plate had these contents already.
    event_id: UUID | None
    # Its prints of which nobody knew the contents. They have them now.
    prints: FilledContents


def say_contents(
    session: Session,
    actor: Actor,
    plate_id: UUID,
    version: int,
    parts: Mapping[UUID, int],
    lines: Mapping[UUID, int],
    *,
    dismiss_unassigned: bool = False,
) -> ContentsSaid:
    """Everything on the plate: copies per part, and per revision for the ``lines`` that are on it
    already. A print of which the contents are known never changes; one of which nobody knew them
    gets these."""
    # Prints are locked before plates and models, as everywhere.
    printer.lock_prints_with_unknown_contents(session, plate_id)
    copies = Counter(parts)

    for part_id, number in _parts_of_lines(session, plate_id, lines).items():
        copies[part_id] += number

    event_id = imports.say_contents(
        session,
        actor,
        plate_id,
        version,
        [imports.PartCopies(part_id, number) for part_id, number in copies.items()],
        dismiss_unassigned=dismiss_unassigned,
    )

    plate = imports.plate_requirements(session, [plate_id]).get(plate_id)
    if plate is None or plate.unassigned_objects:
        return ContentsSaid(event_id, FilledContents((), None))

    return ContentsSaid(event_id, printer.fill_contents(session, actor, plate_id, copies))


def _parts_of_lines(
    session: Session, plate_id: UUID, lines: Mapping[UUID, int]
) -> Mapping[UUID, int]:
    if not lines:
        return {}

    plate = imports.plate_requirements(session, [plate_id]).get(plate_id)
    on_plate = set() if plate is None else {one.revision_id for one in plate.contents}
    refs = library.revision_refs(session, list(lines))

    if not lines.keys() <= on_plate & refs.keys():
        raise ConflictError(
            "What is on this plate changed in the meantime. Open it again.", code="line_gone"
        )

    copies: Counter[UUID] = Counter()

    for revision_id, number in lines.items():
        copies[refs[revision_id].part_id] += number

    return copies


def piece_named(
    session: Session, actor: Actor, plate_id: UUID, revision_id: UUID, copies: int
) -> FilledContents:
    """After "It's a new part" or "It's a new revision" for a piece that nobody recognised.

    ``copies``: how many of it are on the plate, all together."""
    plate = imports.plate_requirements(session, [plate_id]).get(plate_id)

    if plate is None:
        raise NotFoundError("This plate does not exist.")

    if not any(content.revision_id == revision_id for content in plate.contents):
        raise InvalidInputError("This piece isn't on the plate.")

    on_plate = {content.revision_id: content.copies for content in plate.contents}

    return printer.add_named_piece(
        session,
        actor,
        plate_id,
        revision_id,
        copies,
        on_plate=None if plate.unassigned_objects else on_plate,
    )

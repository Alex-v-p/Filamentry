"""Working out what a file or an answer changed about a model, and the entries about that."""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor, LinkedItem
from filamentry.activity.sentences import change
from filamentry.imports import history_text, plates, undo_values
from filamentry.imports.contracts import PlateContent
from filamentry.imports.history import file_items, import_item, log, model_item, plate_item
from filamentry.imports.history_format import figures, part_item, pieces_changed
from filamentry.imports.history_text import PlateChange, PlateFigures
from filamentry.imports.known_parts import linked_objects
from filamentry.imports.models import Estimate, ImportRecord, Plate, Slice, SlicerProject
from filamentry.library import service as library

# --- What a file or an answer changed -----------------------------------------------------------


@dataclass(frozen=True)
class PlateState:
    item: LinkedItem
    is_by_hand: bool  # no file backs it
    contents: tuple[PlateContent, ...]
    estimate: Estimate | None
    slice_id: UUID | None  # what one file says about it, when a slicer made that file


@dataclass(frozen=True)
class ModelState:
    """The plates of a model and the parts its objects are linked to, at one moment."""

    plates: Mapping[UUID, PlateState] = field(default_factory=dict)
    revision_of_object: Mapping[UUID, UUID] = field(default_factory=dict)


def state_of(session: Session, model_id: UUID | None) -> ModelState:
    if model_id is None:
        return ModelState()

    session.flush()
    rows = session.scalars(
        select(Plate).where(Plate.model_id == model_id).order_by(Plate.position, Plate.id)
    )

    return ModelState(
        plates={
            plate.id: PlateState(
                item=plate_item(plate),
                is_by_hand=plate.project_id is None,
                contents=tuple(plates.contents_of(session, plate.id)),
                estimate=plates.current_estimate(session, plate.id),
                slice_id=_id_of(plates.current_slice(session, plate.id)),
            )
            for plate in rows
        },
        revision_of_object={
            row.id: row.revision_id
            for row in linked_objects(session, model_id)
            if row.revision_id is not None
        },
    )


def _id_of(row: Estimate | Slice | None) -> UUID | None:
    return None if row is None else row.id


def _estimate_ids(state: ModelState, plate_ids: Sequence[UUID]) -> dict[str, str | None]:
    """For ``changes``: which figures counted per plate."""
    found = {plate_id: _id_of(state.plates[plate_id].estimate) for plate_id in plate_ids}

    return {str(plate_id): str(known) if known else None for plate_id, known in found.items()}


def _slice_ids(state: ModelState, plate_ids: Sequence[UUID]) -> dict[str, str | None]:
    found = {plate_id: state.plates[plate_id].slice_id for plate_id in plate_ids}

    return {str(plate_id): str(known) if known else None for plate_id, known in found.items()}


def _contents(state: ModelState, plate_ids: Sequence[UUID]) -> dict[str, Any]:
    return {
        str(plate_id): contents_as_json(state.plates[plate_id].contents) for plate_id in plate_ids
    }


def _links(state: ModelState, object_ids: Sequence[UUID]) -> dict[str, str | None]:
    found = {object_id: state.revision_of_object.get(object_id) for object_id in object_ids}

    return {str(object_id): str(known) if known else None for object_id, known in found.items()}


@dataclass(frozen=True)
class Difference:
    """What changed about the plates that were there before, and about the objects of all files."""

    before: ModelState
    after: ModelState

    @property
    def contents(self) -> list[UUID]:
        return [
            plate_id
            for plate_id, old in self.before.plates.items()
            if old.contents != self.after.plates[plate_id].contents
        ]

    @property
    def estimates(self) -> list[UUID]:
        return [
            plate_id
            for plate_id, old in self.before.plates.items()
            if _id_of(old.estimate) != _id_of(self.after.plates[plate_id].estimate)
        ]

    @property
    def slices(self) -> list[UUID]:
        return [
            plate_id
            for plate_id, old in self.before.plates.items()
            if old.slice_id != self.after.plates[plate_id].slice_id
        ]

    @property
    def taken_over(self) -> list[UUID]:
        """Plates entered by hand that a file backs now."""
        return [
            plate_id
            for plate_id, old in self.before.plates.items()
            if old.is_by_hand and not self.after.plates[plate_id].is_by_hand
        ]

    @property
    def attached(self) -> list[UUID]:
        """Plates that the file is of now, also when their figures stay the same."""
        found = {*self.estimates, *self.slices, *self.taken_over}

        return [plate_id for plate_id in self.before.plates if plate_id in found]

    @property
    def has_new_plates(self) -> bool:
        return self.after.plates.keys() != self.before.plates.keys()

    @property
    def links(self) -> list[UUID]:
        old = self.before.revision_of_object
        new = self.after.revision_of_object

        return [key for key in {**old, **new} if old.get(key) != new.get(key)]

    @property
    def relinked(self) -> list[UUID]:
        """Objects that were a copy of another revision before."""
        return [key for key in self.links if key in self.before.revision_of_object]

    @property
    def changed_values(self) -> list[str]:
        return [
            *[undo_values.plate_contents(plate_id) for plate_id in self.contents],
            *[undo_values.plate_estimate(plate_id) for plate_id in self.estimates],
            *[undo_values.plate_slice(plate_id) for plate_id in self.slices],
            *[undo_values.plate_unused(plate_id) for plate_id in self.taken_over],
            *[undo_values.object_link(object_id) for object_id in self.links],
        ]


def difference(session: Session, model_id: UUID, before: ModelState) -> Difference:
    return Difference(before, state_of(session, model_id))


def contents_in_words(
    session: Session,
    changes: Sequence[tuple[LinkedItem, Collection[PlateContent], Collection[PlateContent]]],
) -> list[PlateChange]:
    """Per plate what it printed and what it prints now."""
    used = {content.revision_id for _, old, new in changes for content in (*old, *new)}
    refs = library.revision_refs(session, list(used))

    return [PlateChange(plate, *pieces_changed(old, new, refs)) for plate, old, new in changes]


def contents_as_json(contents: Collection[PlateContent]) -> list[dict[str, object]] | None:
    """For ``changes``; None: not set."""
    return plates.snapshot(list(contents))


# --- Entries about what a file or an answer did -------------------------------------------------


def _contents_changed(session: Session, found: Difference) -> list[PlateChange]:
    changes = [
        (
            found.after.plates[plate_id].item,
            found.before.plates[plate_id].contents,
            found.after.plates[plate_id].contents,
        )
        for plate_id in found.contents
    ]

    return contents_in_words(session, changes)


def _figures_in_words(estimate: Estimate | None) -> str | None:
    """None: the plate has no estimate, which is something else than unknown figures."""
    return None if estimate is None else figures(estimate)


def _parts_now(session: Session, found: Difference, object_ids: Sequence[UUID]) -> list[LinkedItem]:
    """The parts that these objects are copies of now."""
    now = [found.after.revision_of_object.get(object_id) for object_id in object_ids]
    refs = library.revision_refs(session, [revision_id for revision_id in now if revision_id])
    # The only part of a simple model is never mentioned.
    parts = {ref.part_id: part_item(ref) for ref in refs.values() if ref.part_name}

    return list(parts.values())


def _old_and_new(found: Difference) -> dict[str, Any]:
    """For ``changes``: only the kinds of values that did change."""
    before, after = found.before, found.after
    changes = {}

    if found.estimates:
        changes["estimate"] = change(
            _estimate_ids(before, found.estimates), _estimate_ids(after, found.estimates)
        )

    if found.slices:
        changes["slice"] = change(_slice_ids(before, found.slices), _slice_ids(after, found.slices))

    if found.contents:
        changes["contents"] = change(
            _contents(before, found.contents), _contents(after, found.contents)
        )

    if found.links:
        changes["links"] = change(_links(before, found.links), _links(after, found.links))

    return changes


def record_parts_answer(
    session: Session, actor: Actor, project: SlicerProject, before: ModelState
) -> None:
    """The owner said which parts the objects of a file are.

    An answer that changes nothing has no entry. Parts that were added or changed on the way have
    entries of their own, from the library.
    """
    found = difference(session, project.model_id, before)
    file = LinkedItem("file", project.model_file_id, project.display_name)
    _record_parts(session, actor, project.model_id, [file], found, found.links)


def _record_parts(
    session: Session,
    actor: Actor,
    model_id: UUID,
    files: Sequence[LinkedItem],
    found: Difference,
    object_ids: Sequence[UUID],
) -> None:
    """Other parts on the plates or, without a plate, other parts for these objects."""
    parts = _parts_now(session, found, object_ids)
    model = model_item(session, model_id)

    if found.contents:
        words = history_text.plate_contents_changed(actor, model, _contents_changed(session, found))
    elif parts:
        words = history_text.shapes_linked(actor, model, files, parts)
    else:
        return

    log(
        session,
        actor,
        "parts.linked",
        words.sentence,
        words.detail,
        target=model,
        items=[*words.items, *parts, *files],
        changes=_old_and_new(found),
        changed_values=found.changed_values,
        can_undo=True,
    )


def _objects_to_tell(
    record: ImportRecord, found: Difference, *, is_new_part_or_revision: bool = False
) -> list[UUID]:
    """The objects whose link to a part is news of its own.

    A plate that comes with the file shows what is on it. A file that was added to a revision, or
    that a new part or revision was made from, says by itself which part it is.
    """
    says_its_part = is_new_part_or_revision or record.target_revision_id is not None

    if found.has_new_plates or says_its_part:
        return found.relinked

    return found.links


def has_own_entry(session: Session, record: ImportRecord, found: Difference) -> bool:
    """Whether ``record_file_changes`` has something to say."""
    if found.attached or found.contents:
        return True

    return bool(_parts_now(session, found, _objects_to_tell(record, found)))


def record_file_changes(
    session: Session,
    actor: Actor,
    record: ImportRecord,
    found: Difference,
    *,
    is_new_part_or_revision: bool = False,
) -> None:
    """What a file changed about plates and objects that were there already, in one entry.

    ``actor`` is the app when the file found its place by itself. ``is_new_part_or_revision``: a
    part or revision was just made from the file, which has an entry of its own.
    """
    if record.model_id is None:
        return

    attached_to = found.attached

    if not attached_to:
        objects = _objects_to_tell(record, found, is_new_part_or_revision=is_new_part_or_revision)
        _record_parts(session, actor, record.model_id, file_items(record), found, objects)
        return

    model = model_item(session, record.model_id)
    figures_now = [
        PlateFigures(
            found.after.plates[plate_id].item,
            _figures_in_words(found.before.plates[plate_id].estimate),
            _figures_in_words(found.after.plates[plate_id].estimate),
        )
        for plate_id in attached_to
    ]
    words = history_text.file_attached(
        actor,
        model,
        record.file_name,
        figures_now,
        contents=_contents_changed(session, found),
    )
    log(
        session,
        actor,
        "estimate.attached",
        words.sentence,
        words.detail,
        target=model,
        items=[*words.items, *file_items(record)],
        changes=_old_and_new(found),
        changed_values=found.changed_values,
        can_undo=True,
    )


def record_file_answer(
    session: Session,
    actor: Actor,
    record: ImportRecord,
    before: ModelState,
    *,
    is_new_part_or_revision: bool = False,
) -> None:
    """The owner said where a file belongs or what it is, which can change what was there."""
    if record.model_id is not None:
        found = difference(session, record.model_id, before)
        record_file_changes(
            session, actor, record, found, is_new_part_or_revision=is_new_part_or_revision
        )


def record_same_file(
    session: Session, actor: Actor, record: ImportRecord, *, is_new_model: bool
) -> None:
    """The owner kept a file that the app already had, and now both of its models are known."""
    if not record.keep_separate or record.duplicate_of_id is None or record.model_id is None:
        return

    known_model_id = session.get_one(ImportRecord, record.duplicate_of_id).model_id

    if known_model_id is None or known_model_id == record.model_id:
        return

    known = model_item(session, known_model_id)
    own = model_item(session, record.model_id)

    if is_new_model:
        words = history_text.models_kept_apart(actor, known, own)
    else:
        words = history_text.same_file_linked(actor, record.file_name, known, own)

    log(
        session,
        actor,
        "file.duplicate_linked",
        words.sentence,
        words.detail,
        target=import_item(record),
        items=[*words.items, *file_items(record)],
        changed_values=[undo_values.same_file(record.id)],
        can_undo=True,
        dedupe_key=f"imports:same_file:{record.id}",
    )

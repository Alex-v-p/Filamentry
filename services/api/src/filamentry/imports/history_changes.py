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
from filamentry.imports.history_text import PlateChange
from filamentry.imports.known_parts import linked_objects
from filamentry.imports.models import Estimate, ImportRecord, Plate, SlicerProject
from filamentry.library import service as library

# --- What a file or an answer changed -----------------------------------------------------------


@dataclass(frozen=True)
class PlateState:
    item: LinkedItem
    is_by_hand: bool  # no file backs it
    contents: tuple[PlateContent, ...]
    estimate: Estimate | None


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
            )
            for plate in rows
        },
        revision_of_object={
            row.id: row.revision_id
            for row in linked_objects(session, model_id)
            if row.revision_id is not None
        },
    )


def _id_of(estimate: Estimate | None) -> UUID | None:
    return None if estimate is None else estimate.id


def _figures_of(estimate: Estimate | None) -> tuple[Any, ...] | None:
    if estimate is None:
        return None

    return (estimate.source, estimate.channels, estimate.total_grams, estimate.duration_s)


def _estimate_ids(state: ModelState, plate_ids: Sequence[UUID]) -> dict[str, str | None]:
    """For ``changes``: which figures counted per plate."""
    found = {plate_id: _id_of(state.plates[plate_id].estimate) for plate_id in plate_ids}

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
    def has_other_figures(self) -> bool:
        """False when new estimates say the same as the ones they replaced."""
        return any(
            _figures_of(self.before.plates[plate_id].estimate)
            != _figures_of(self.after.plates[plate_id].estimate)
            for plate_id in self.estimates
        )

    @property
    def taken_over(self) -> list[UUID]:
        """Plates entered by hand that a file backs now."""
        return [
            plate_id
            for plate_id, old in self.before.plates.items()
            if old.is_by_hand and not self.after.plates[plate_id].is_by_hand
        ]

    @property
    def changed_plates(self) -> bool:
        """Whether a plate that was there before is different now."""
        return bool(self.has_other_figures or self.taken_over or self.contents)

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
        words = history_text.parts_linked(actor, model, parts)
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


def record_file_changes(
    session: Session, actor: Actor, record: ImportRecord, found: Difference
) -> None:
    """What a file changed about plates and objects that were there already, in one entry."""
    if record.model_id is None:
        return

    attached_to = [
        plate_id
        for plate_id in found.before.plates
        if plate_id in found.estimates or plate_id in found.taken_over
    ]

    if not attached_to:
        _record_parts(session, actor, record.model_id, file_items(record), found, found.relinked)
        return

    model = model_item(session, record.model_id)
    figures_changed = [
        PlateChange(
            found.after.plates[plate_id].item,
            figures(found.before.plates[plate_id].estimate),
            figures(found.after.plates[plate_id].estimate),
        )
        for plate_id in found.estimates
    ]
    words = history_text.file_attached(
        actor,
        model,
        record.file_name,
        [found.after.plates[plate_id].item for plate_id in attached_to],
        figures=figures_changed,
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
    session: Session, actor: Actor, record: ImportRecord, before: ModelState
) -> None:
    """The owner said where a file belongs or what it is, which can change what was there."""
    if record.model_id is not None:
        found = difference(session, record.model_id, before)
        record_file_changes(session, actor, record, found)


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

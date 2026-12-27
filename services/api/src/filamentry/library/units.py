""" "Which unit is this file in?", and sizes that the owner typed (D2, "Size and units").

Nothing here changes a file, an estimate or a plan. ``imports`` hears that a unit changed through
``core/listeners.py``.
"""

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.activity.sentences import change
from filamentry.core.clock import utc_now
from filamentry.core.errors import ChangedElsewhereError, ConflictError, InvalidInputError
from filamentry.core.listeners import announce
from filamentry.library import history_page_text, history_text
from filamentry.library.contracts import MeasuredSize, SizeMm, SizeOrigin, SizeUnit, UnitSave
from filamentry.library.files import file_facts
from filamentry.library.models import FileFacts, Model, ModelFile, Part, Revision
from filamentry.library.records import (
    active_parts,
    check_is_there,
    get_model,
    get_revision,
    lock_revision,
    log,
    model_item,
    part_item,
    revision_item,
)
from filamentry.library.shape_files import shape_files
from filamentry.library.sizes import (
    change_measured_size,
    is_close,
    size_file,
    size_in_words,
    size_of,
    unit_that_fits,
)
from filamentry.library.undo_rows import MODEL_ROWS, rows_of
from filamentry.library.undo_values import model_value, revision_value


def set_unit(session: Session, actor: Actor, revision_id: UUID, save: UnitSave) -> UUID | None:
    """The owner says what the numbers in the file of a revision mean, or what he measured.

    A measurement that agrees with a unit sets that unit as well. The other revisions get the
    unit, never the measurement. One entry for all of it; None: nothing changed.
    """
    model, part, revision = lock_revision(session, revision_id)
    check_is_there(part, revision)
    revision.check_version(save.version)

    if (save.choice is None) == (save.measured is None):
        raise InvalidInputError("Choose a unit, or enter what you measured.")

    files = _Files(session, model)
    others = _others(session, model, revision, save.also_revision_ids)
    before = rows_of(session, [model.id], tables=("revision",))
    old_unit = _unit_now(revision)
    old_size, unit = _save_own(revision, files.facts_of(revision), save)
    changed = [revision] if _unit_now(revision) != old_unit else []

    if unit is not None and unit is not SizeUnit.UNKNOWN:
        for other in others:
            facts = files.facts_of(other)
            size = size_of(other, facts)

            # "Also for revision a" is only there for revisions without a unit in their file.
            if facts is None or size.file_has_unit:
                raise InvalidInputError(f"The file of revision {other.label} has its own unit.")

            # Set on another device since the page showed it as a revision without a unit.
            if other.unit_choice is not None and other.unit_choice != unit:
                raise ChangedElsewhereError()

            if other.unit_choice != unit:
                other.unit_choice = unit
                other.unit_set_at = utc_now()
                changed.append(other)

    new_size = size_of(revision, files.facts_of(revision)).measured
    changes = {}

    if changed:
        changes["unit"] = change(old_unit, unit)

    if new_size != old_size:
        changes["size"] = change(size_in_words(old_size), size_in_words(new_size))

    if not changes:
        return None

    item = model_item(model)
    words = (
        history_page_text.unit_set(
            files.name_of(revision) or f"revision {revision.label}",
            (old_unit, unit),
            also=[one.label for one in changed if one is not revision],
            size=history_text.field_change("size", changes["size"]) if "size" in changes else None,
        )
        if changed
        else history_text.model_field_changed(
            item, history_text.field_change("size", changes["size"])
        )
    )
    changed_values = [revision_value(one.id, "unit") for one in changed]

    if "size" in changes:
        changed_values.append(revision_value(revision.id, "size"))

    announce_units(session, actor, [one.id for one in changed])

    return log(
        session,
        actor,
        "revision.unit_set" if changed else "revision.measured",
        item,
        words.sentence,
        words.detail,
        models=[item],
        before=before,
        items=[
            *[revision_item(model, _part_of(session, one), one) for one in changed or [revision]],
            part_item(model, part),
        ],
        changes=changes,
        changed_values=changed_values,
    )


@dataclass(frozen=True)
class UnitsChanged:
    """Announced when the owner said, or took back, what the numbers of these revisions mean."""

    revision_ids: tuple[UUID, ...]
    actor: Actor


def announce_units(session: Session, actor: Actor, revision_ids: Collection[UUID]) -> None:
    if revision_ids:
        session.flush()
        announce(session, UnitsChanged(tuple(sorted(revision_ids)), actor))


def unit_choices(session: Session, revision_ids: Collection[UUID]) -> dict[UUID, SizeUnit]:
    """What the owner said. A revision of which he never said it is left out: mm is assumed."""
    rows = session.execute(
        select(Revision.id, Revision.unit_choice).where(
            Revision.id.in_(revision_ids), Revision.unit_choice.is_not(None)
        )
    )

    return {revision_id: SizeUnit(unit) for revision_id, unit in rows if unit is not None}


def note_unit(session: Session, actor: Actor, revision_id: UUID, unit: SizeUnit) -> None:
    """The unit that the owner named while he added the file of this revision.

    What he said about a revision that was there already stays: only its page changes that. Without
    an entry of its own: it is a part of adding the file. The caller locked the model.
    """
    revision = get_revision(session, revision_id)

    if revision.unit_choice is None:
        revision.unit_choice = unit
        revision.unit_set_at = utc_now()
        announce_units(session, actor, [revision_id])


def _save_own(
    revision: Revision, facts: FileFacts | None, save: UnitSave
) -> tuple[MeasuredSize | None, SizeUnit | None]:
    """Returns the measurement from before, and the unit that the file has from now on."""
    size = size_of(revision, facts)
    numbers = size.file_numbers

    if save.measured is not None:
        old = change_measured_size(revision, save.measured)
        unit = (
            unit_that_fits(save.measured, numbers) if numbers and not size.file_has_unit else None
        )
    else:
        if numbers is None:
            raise ConflictError("This revision has no file with a size.", code="no_shape")

        if size.file_has_unit:
            raise ConflictError("The file says its own unit.", code="unit_in_file")

        unit = save.choice
        old = size.measured

    if unit is not None and unit != revision.unit_choice:
        revision.unit_choice = unit
        revision.unit_set_at = utc_now()

    # An earlier measurement that doesn't go with the unit he chooses now is overtaken by it.
    if save.measured is None and old is not None:
        in_file = _size_from_file(revision, facts, old)

        if in_file is None or not is_close(old, in_file):
            change_measured_size(revision, None)

    return old, unit


def _size_from_file(
    revision: Revision, facts: FileFacts | None, measured: MeasuredSize
) -> SizeMm | None:
    size = size_of(revision, facts)

    return size.in_file if size.origin is SizeOrigin.MEASURED else size.value


def _unit_now(revision: Revision) -> SizeUnit | None:
    return SizeUnit(revision.unit_choice) if revision.unit_choice else None


def _part_of(session: Session, revision: Revision) -> Part:
    return session.get_one(Part, revision.part_id)


def _others(
    session: Session, model: Model, revision: Revision, revision_ids: Sequence[UUID]
) -> list[Revision]:
    wanted = set(revision_ids) - {revision.id}
    found = session.scalars(
        select(Revision)
        .join(Part, Part.id == Revision.part_id)
        .where(Revision.id.in_(wanted), Part.model_id == model.id, Revision.archived_at.is_(None))
        .order_by(Revision.id)
        .execution_options(populate_existing=True)
    ).all()

    if len(found) != len(wanted):
        raise InvalidInputError("Choose revisions of this model.")

    return list(found)


class _Files:
    """The files of a model with what was read from them."""

    def __init__(self, session: Session, model: Model) -> None:
        self.references = session.scalars(
            select(ModelFile)
            .where(ModelFile.model_id == model.id)
            .order_by(ModelFile.created_at, ModelFile.id)
        ).all()
        self.facts = file_facts(session, [one.stored_file_id for one in self.references])
        self.is_only_part = len(active_parts(session, model.id)) == 1
        revision_ids = session.scalars(
            select(Revision.id)
            .join(Part, Part.id == Revision.part_id)
            .where(Part.model_id == model.id, Revision.archived_at.is_(None))
        ).all()
        self._shape_files = shape_files(session, revision_ids)

    def file_of(self, revision: Revision) -> ModelFile | None:
        return size_file(
            revision.id,
            self.references,
            self.facts,
            is_only_part=self.is_only_part,
            shape_file_id=self._shape_files.get(revision.id),
        )

    def facts_of(self, revision: Revision) -> FileFacts | None:
        file = self.file_of(revision)

        return self.facts.get(file.stored_file_id) if file else None

    def name_of(self, revision: Revision) -> str | None:
        file = self.file_of(revision)

        return file.display_name if file else None


def set_model_size(
    session: Session, actor: Actor, model_id: UUID, *, version: int, size: MeasuredSize | None
) -> UUID | None:
    """The size of a model that has no revision yet. The first one takes it over."""
    model = get_model(session, model_id, lock=True)
    model.check_version(version)
    has_revision = session.scalar(
        select(Revision.id)
        .join(Part, Part.id == Revision.part_id)
        .where(Part.model_id == model.id, Revision.archived_at.is_(None))
        .limit(1)
    )

    if has_revision is not None:
        raise ConflictError(
            "This model has a revision now. Enter the size there.", code="has_revision"
        )

    before = rows_of(session, [model.id], tables=MODEL_ROWS)
    old = change_measured_size(model, size)
    session.flush()
    new = size if size and any(side is not None for side in size.sides) else None

    if new == old:
        return None

    changes = {"size": change(size_in_words(old), size_in_words(new))}
    item = model_item(model)
    words = history_text.model_field_changed(
        item, history_text.field_change("size", changes["size"])
    )

    return log(
        session,
        actor,
        "model.measured",
        item,
        words.sentence,
        words.detail,
        models=[item],
        before=before,
        changes=changes,
        changed_values=[model_value(model.id, "size")],
    )

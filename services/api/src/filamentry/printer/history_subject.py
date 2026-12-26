"""What a print was of, in the names of this moment: the model, its plate, parts and revisions."""

import re
from collections.abc import Collection
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import LinkedItem, Wording
from filamentry.core.errors import NotFoundError
from filamentry.core.text import visible_text
from filamentry.imports.contracts import PlateRequirement
from filamentry.library import service as library
from filamentry.library.contracts import RevisionRef
from filamentry.printer.contents import contents_of, known_plate
from filamentry.printer.models import Attempt


@dataclass(frozen=True)
class PrintSubject:
    """``model`` None: the print is not linked to one, so only its own name is known.

    ``part`` and ``revision_label`` are only there when the print was of exactly one revision and
    nothing else. ``part`` is None in a model with one part, which no sentence mentions.
    """

    print: LinkedItem
    model: LinkedItem | None = None
    plate: LinkedItem | None = None
    has_several_parts: bool = False
    part: LinkedItem | None = None
    revision_label: str | None = None
    # Every model, part, revision and plate it belongs to, also those no sentence names.
    items: tuple[LinkedItem, ...] = ()
    revision_ids: tuple[UUID, ...] = ()

    @property
    def called(self) -> Wording:
        """The print itself, by its own name."""
        return t"the print {self.print}" if self.print.name else "a print"

    @property
    def outcome_of(self) -> Wording:
        """After "Saved the result of": ``Cable comb, revision b``, ``plate 05 of NAS enclosure``.

        The result of a plate names the plate, because its parts have revisions of their own.
        """
        if self.model is None:
            return t"{self.print}" if self.print.name else "a print"

        if self.has_several_parts and self.plate is not None:
            return self.piece

        return t"{self.piece}{self._revision}"

    @property
    def print_of(self) -> Wording:
        """After "Corrected": ``the print of Cable comb``."""
        if self.model is None:
            return self.called

        return t"the print of {self.piece}"

    @property
    def outcome_in_model(self) -> Wording:
        """What follows "You saved the result" in the history of the model itself."""
        if self.has_several_parts and self.plate is not None:
            return t" of {self.plate}"

        if self.part is not None:
            return t" of {self.part}{self._revision}"

        return self._revision

    @property
    def print_in_model(self) -> Wording:
        """What follows "You corrected the print" in the history of the model itself."""
        if self.has_several_parts and self.plate is not None:
            return t" of {self.plate}"

        return "" if self.part is None else t" of {self.part}"

    @property
    def piece(self) -> Wording:
        """What was printed, without its revision. Only for a print that is linked to a model."""
        if self.has_several_parts and self.plate is not None:
            return t"{self.plate} of {self.model}"

        return t"{self.model}" if self.part is None else t"{self.part} in {self.model}"

    @property
    def _revision(self) -> str:
        return "" if self.revision_label is None else f", revision {self.revision_label}"


def print_item(attempt: Attempt) -> LinkedItem:
    return LinkedItem("attempt", attempt.id, visible_text(attempt.label))


def subject_of(session: Session, attempt: Attempt) -> PrintSubject:
    """As the print is linked now."""
    return _subject(
        session,
        attempt,
        known_plate(session, attempt.plate_id),
        [row.revision_id for row in contents_of(session, attempt.id)],
        is_complete=attempt.contents_known,
    )


def print_and_models(session: Session, attempt: Attempt) -> tuple[LinkedItem, ...]:
    """What the history finds an alert of this print under."""
    subject = subject_of(session, attempt)

    return (subject.print, *(item for item in subject.items if item.kind == "model"))


def subject_on_plate(session: Session, attempt: Attempt, plate_id: UUID) -> PrintSubject:
    """As it will be when the print is linked to this plate."""
    plate = known_plate(session, plate_id)
    contents = plate.contents if plate else ()

    return _subject(
        session,
        attempt,
        plate,
        [content.revision_id for content in contents],
        is_complete=plate is not None and plate.contents_known and not plate.unassigned_objects,
    )


def _subject(
    session: Session,
    attempt: Attempt,
    plate: PlateRequirement | None,
    revision_ids: Collection[UUID],
    *,
    is_complete: bool,
) -> PrintSubject:
    refs = sorted(
        library.revision_refs(session, list(revision_ids)).values(),
        key=lambda ref: (ref.model_name, ref.part_name or "", ref.revision_label, ref.revision_id),
    )
    models = {ref.model_id: LinkedItem("model", ref.model_id, ref.model_name) for ref in refs}
    plate_item = None if plate is None else _plate_item(plate)
    model = None
    has_several_parts = any(ref.part_name is not None for ref in refs)

    if plate is not None and plate.model_id in models:
        model = models[plate.model_id]
    elif plate is not None:
        model, has_several_parts = _model_without_known_part(session, plate.model_id)
    elif len(models) == 1:
        [model] = models.values()

    only = refs[0] if len(refs) == 1 and is_complete else None
    # A part of another model than the plate's own says nothing about that one.
    is_of_model = only is not None and model is not None and only.model_id == model.id
    others = [item for item in models.values() if model is None or item.id != model.id]

    return PrintSubject(
        print=print_item(attempt),
        model=model,
        plate=plate_item,
        has_several_parts=has_several_parts or len(refs) > 1,
        part=part_item(only) if only and is_of_model and only.part_name else None,
        revision_label=only.revision_label if only and is_of_model else None,
        items=(
            *([model] if model else []),
            *others,
            *([plate_item] if plate_item else []),
            *{ref.part_id: part_item(ref) for ref in refs}.values(),
            *(_revision_item(ref) for ref in refs),
        ),
        revision_ids=tuple(ref.revision_id for ref in refs),
    )


def _model_without_known_part(session: Session, model_id: UUID) -> tuple[LinkedItem | None, bool]:
    """The model of a plate of which no part is known, and whether it has several parts."""
    try:
        model = library.model_context(session, model_id)
    except NotFoundError:
        # Deleted since: the print then only has its own name.
        return None, False

    return LinkedItem("model", model_id, model.name), any(part.name for part in model.parts)


def _plate_item(plate: PlateRequirement) -> LinkedItem:
    """``Plate 05`` stands inside a sentence as ``plate 05``. A name of the owner stays as it is."""
    # A plate saved before names had to show something can still have an empty one.
    called = visible_text(plate.name) or f"Plate {plate.slicer_plate_id}"
    name = re.sub(r"^Plate (?=\d)", "plate ", called)

    return LinkedItem("plate", plate.plate_id, name)


def part_item(ref: RevisionRef) -> LinkedItem:
    # The only part of a simple model goes by the name of the model, as in the library.
    return LinkedItem("part", ref.part_id, ref.part_name or ref.model_name)


def _revision_item(ref: RevisionRef) -> LinkedItem:
    owner = f"{ref.part_name} in {ref.model_name}" if ref.part_name else ref.model_name

    return LinkedItem("revision", ref.revision_id, f"{owner}, revision {ref.revision_label}")

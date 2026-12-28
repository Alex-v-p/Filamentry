"""Where a file belongs: the rules of "Which page a file opens" in D3, in their order.

Each rule looks at what the library has now, so they are worked out again whenever a page opens.
The first one that applies asks its question. ``None``: nothing applies, the file is a new model.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.imports import filing, gcode_names, plate_matching
from filamentry.imports.contracts import ImportStatus
from filamentry.imports.contracts_adding import Belongs, QuestionCode, ShapeMatch
from filamentry.imports.grouping import group_objects
from filamentry.imports.known_models import KnownLibrary, KnownModel, ShapeIndex
from filamentry.imports.models import ImportRecord
from filamentry.imports.objects import file_objects
from filamentry.imports.pairing import goes_with, parsed_of
from filamentry.imports.parsing.types import ParsedFile
from filamentry.imports.schemas_adding import BelongsTo, ChoiceOut, QuestionOut
from filamentry.imports.shape_matches import from_json
from filamentry.library import service as library
from filamentry.library.contracts import FileRole, RevisionRef


@dataclass(frozen=True)
class _Asked:
    """One import with what the rules need to know about it."""

    record: ImportRecord
    parsed: ParsedFile | None
    partners: tuple[ImportRecord, ...]
    models: tuple[KnownModel, ...]
    index: ShapeIndex

    @property
    def in_use(self) -> list[KnownModel]:
        """Archived models only take part in the first rule."""
        return [model for model in self.models if not model.is_archived]

    @property
    def name(self) -> str:
        return gcode_names.base_name(self.record.file_name, self.parsed)


def question_about_place(
    session: Session,
    record: ImportRecord,
    *,
    only_model_id: UUID | None = None,
    known: KnownLibrary | None = None,
) -> QuestionOut | None:
    """``only_model_id``: the file is being added to this model, so no other one is asked about.
    ``known``: shared between the files of a list."""
    known = known or KnownLibrary(session, None if only_model_id is None else [only_model_id])
    asked = _Asked(
        record=record,
        parsed=parsed_of(record),
        partners=tuple(goes_with(session, record)) if only_model_id is None else (),
        models=tuple(known.models),
        index=known.index(from_json(record.shape_matches)),
    )

    if record.role != FileRole.MODEL:
        return _which_model(asked) if only_model_id is None else None

    if only_model_id is None and (same_file := _same_file(session, asked)):
        return same_file

    if asked.parsed is None:
        return None

    if asked.parsed.geometry is not None:
        found = _same_project(asked) or _by_shape(asked)
    elif filing.is_slice_only(asked.parsed):
        found = _which_plate(asked)
    else:
        # Too detailed for its shape to be read: rules 2 and 3 can't look at it.
        found = None

    if found is None and only_model_id is None:
        found = _saved_link(session, asked)

    return found


# --- Another shape than the revision, on the page of a model ---


def question_about_other_shape(
    session: Session, record: ImportRecord, model_id: UUID, revision_id: UUID | None
) -> QuestionOut | None:
    """ "It's a new revision" or "Add it to revision b" (D2 M28.27), with nothing chosen.

    For a file with one shape that the model, which has one part, doesn't have. ``revision_id``:
    the one the form was opened on; null takes the one in use. ``None``: nothing to ask, also
    when the shape of the file or of the model isn't known.
    """
    parsed = parsed_of(record)

    if parsed is None or parsed.geometry is None:
        return None

    [model] = KnownLibrary(session, [model_id]).models
    groups = group_objects(file_objects(parsed, record.file_name))

    if len(model.parts) != 1 or len(groups) != 1 or not model.shapes:
        return None

    fingerprint = groups[0].fingerprint

    if fingerprint is None or fingerprint in model.shapes:
        return None

    ref = model.parts[0].best_revision

    if revision_id is not None:
        ref = library.revision_refs(session, [revision_id]).get(revision_id, ref)

    if ref is None:
        return None

    choices = [
        _of_revision(model, ref, kind, []) for kind in (Belongs.NEW_REVISION, Belongs.REVISION)
    ]

    return _question(QuestionCode.CLOSE_SHAPE, choices, suggest=False)


# --- 1. The same file -----------------------------------------------------------------------------


def _same_file(session: Session, asked: _Asked) -> QuestionOut | None:
    known = models_with_bytes(session, asked.record)

    if not known:
        return None

    models = {model.model_id: model for model in asked.models}
    sliced = [one for one in asked.partners if one.role == FileRole.MODEL]
    new_slices = [one for one in sliced if not models_with_bytes(session, one)]

    # The project is known and its sliced file is new: only the figures are news (B84).
    if new_slices:
        model = next((models[one] for one in known if one in models), None)

        if model is not None and not model.is_archived:
            choice = _of_model(model, Belongs.PROJECT, reasons=["same_file"])

            return _question(QuestionCode.SAME_PROJECT, [choice])

    choices = [
        _of_model(models[model_id], Belongs.WHOLE_MODEL, reasons=["same_file"])
        for model_id in known
        if model_id in models
    ]

    return _question(QuestionCode.SAME_FILE, choices, suggest=False) if choices else None


def models_with_bytes(session: Session, record: ImportRecord) -> list[UUID]:
    """Models that hold these bytes. The one that was added first comes first."""
    rows = session.scalars(
        select(ImportRecord.model_id)
        .where(
            ImportRecord.stored_file_id == record.stored_file_id,
            ImportRecord.id != record.id,
            ImportRecord.status == ImportStatus.DONE,
            ImportRecord.model_id.is_not(None),
        )
        .order_by(ImportRecord.added_at.nulls_first(), ImportRecord.id)
    )

    return list(dict.fromkeys(row for row in rows if row is not None))


# --- 2. The same project again --------------------------------------------------------------------


def _same_project(asked: _Asked) -> QuestionOut | None:
    """At least half of the parts in the file have a shape that the model has, or the name is the
    same and one part matches. Only for a model with two or more parts."""
    if asked.parsed is None:
        return None

    groups = group_objects(file_objects(asked.parsed, asked.record.file_name))
    ranked = []

    for age, model in enumerate(asked.in_use):
        if len(model.parts) < 2:
            continue

        same_shape = sum(
            1
            for group in groups
            if group.fingerprint
            and (best := asked.index.best(group.fingerprint, model.shapes))
            and best[0] is ShapeMatch.SAME
        )
        part_names = {gcode_names.comparable(part.name) for part in model.parts if part.name}
        by_name = sum(1 for group in groups if gcode_names.comparable(group.name) in part_names)
        has_same_name = model.is_called(asked.record.file_name)
        is_half = len(groups) > 1 and 2 * same_shape >= len(groups)

        if (same_shape and is_half) or (has_same_name and (same_shape or by_name)):
            reasons = ["same_shapes"] if is_half else []
            reasons += ["same_name"] if has_same_name else []
            choice = _of_model(model, Belongs.PROJECT, reasons=reasons)
            ranked.append(((not is_half, not has_same_name, age), choice))

    if not ranked:
        return None

    ranked.sort(key=lambda entry: entry[0])

    return _question(QuestionCode.SAME_PROJECT, [choice for _, choice in ranked])


# --- 3. By its shape ------------------------------------------------------------------------------


def _by_shape(asked: _Asked) -> QuestionOut | None:
    if asked.parsed is None:
        return None

    groups = group_objects(file_objects(asked.parsed, asked.record.file_name))
    fingerprints = {group.fingerprint for group in groups}
    by_match: dict[ShapeMatch, list[ChoiceOut]] = {}

    # A file with more parts goes on: the model with one of them is listed first there.
    if len(fingerprints) == 1 and (fingerprint := next(iter(fingerprints))):
        for model in asked.in_use:
            best = asked.index.best(fingerprint, model.shapes)

            if best is not None:
                by_match.setdefault(best[0], []).append(_of_shape(asked, model, *best))

    if same := by_match.get(ShapeMatch.SAME):
        return _question(QuestionCode.SAME_SHAPE, _named_first(asked, same))

    near = [*by_match.get(ShapeMatch.CLOSE, []), *by_match.get(ShapeMatch.MIRRORED, [])]

    if near:
        return _question(QuestionCode.CLOSE_SHAPE, near)

    if without_shape := [
        _of_model(model, Belongs.FIRST_SHAPE, reasons=["name_in_file_name"])
        for model in asked.in_use
        if not model.shapes and model.plates and gcode_names.is_named_in(model.name, asked.name)
    ]:
        return _question(QuestionCode.SHAPE_FOR_MODEL, without_shape)

    if len(groups) != 1:
        return None

    same_name = [
        _of_revision(model, _part_called(model, asked), Belongs.NEW_REVISION, ["same_name"])
        for model in asked.in_use
        if model.shapes and model.is_called(asked.record.file_name)
    ]

    return _question(QuestionCode.CLOSE_SHAPE, same_name) if same_name else None


def _of_shape(asked: _Asked, model: KnownModel, match: ShapeMatch, ref: RevisionRef) -> ChoiceOut:
    # A mirrored shape is never the same part "sliced again".
    kind = Belongs.NEW_REVISION if match is ShapeMatch.MIRRORED else Belongs.REVISION
    reasons = ["same_name"] if model.is_called(asked.record.file_name) else []
    choice = _of_revision(model, ref, kind, reasons)

    return choice.model_copy(update={"match": match})


def _part_called(model: KnownModel, asked: _Asked) -> RevisionRef | None:
    wanted = gcode_names.comparable(asked.record.file_name)
    parts = [
        part
        for part in model.parts
        if len(model.parts) == 1 or (part.name and gcode_names.comparable(part.name) == wanted)
    ]

    return parts[0].best_revision if len(parts) == 1 else None


def _named_first(asked: _Asked, choices: Sequence[ChoiceOut]) -> list[ChoiceOut]:
    return sorted(choices, key=lambda one: "same_name" not in one.reasons)


# --- 4. Only grams and time -----------------------------------------------------------------------


def _which_plate(asked: _Asked) -> QuestionOut | None:
    if asked.parsed is None or not asked.parsed.plates:
        return None

    choices = []
    suggested = []

    for model in asked.in_use:
        fits = plate_matching.fitting_plates(asked.parsed, asked.record.file_name, model)

        if fits is None:
            continue

        for fit in fits.plates:
            choice = _of_model(model, Belongs.PLATE, reasons=list(fit.reasons)).model_copy(
                update={
                    "plate_id": fit.plate.plate_id,
                    "plate_number": fit.plate.slicer_plate_id,
                    "plate_name": fit.plate.name,
                }
            )
            choices.append((not fit.reasons, choice))

        # Several plates in the file: they find their own by number once the project is chosen.
        if fits.is_whole_project:
            choice = _of_model(model, Belongs.PROJECT, reasons=["same_plates"])
            choices.append((False, choice))
            suggested.append(choice)
        elif not fits.plates:
            # Only its name is in the file name, so the owner has to say so.
            choice = _of_model(model, Belongs.PROJECT, reasons=["name_in_file_name"])
            choices.append((True, choice))
        elif fits.only is not None:
            suggested.append(next(c for _, c in choices if c.plate_id == fits.only))

    if not choices:
        return None

    choices.sort(key=lambda entry: entry[0])
    question = _question(QuestionCode.WHICH_PLATE, [one for _, one in choices], suggest=False)

    # Beforehand only when exactly one fits, in the whole library.
    if len(suggested) == 1:
        return question.model_copy(update={"suggested": _answer_of(suggested[0])})

    return question


# --- 5 and 6. A saved link, and files without a model ---


def _saved_link(session: Session, asked: _Asked) -> QuestionOut | None:
    """A link without a printable file, whose whole name is in the file name."""
    printable = {model.model_id for model in asked.models if model.plates or model.shapes}
    matches = [
        match
        for match in library.link_only_matches(session, asked.record.file_name)
        if gcode_names.is_named_in(match.model_name, asked.name) and match.model_id not in printable
    ]
    choices = [
        ChoiceOut(
            kind=Belongs.WHOLE_MODEL,
            model_id=match.model_id,
            model_name=match.model_name,
            reasons=["name_in_file_name"],
        )
        for match in matches
    ]

    return _question(QuestionCode.SAVED_LINK, choices) if choices else None


def _which_model(asked: _Asked) -> QuestionOut:
    """Always asked: a photo or a note says nothing about what it belongs to."""
    names = [asked.record.file_name, *(one.file_name for one in asked.partners)]
    named = [
        model
        for model in asked.in_use
        if any(gcode_names.is_named_in(model.name, name) for name in names)
    ]
    text = {word for name in names for word in gcode_names.words(gcode_names.comparable(name))}
    sharing = [
        model
        for model in asked.in_use
        if model not in named and text & gcode_names.words(model.name)
    ]
    choices = [
        _of_model(model, Belongs.WHOLE_MODEL, reasons=[reason])
        for models, reason in ((named, "name_in_file_name"), (sharing, "shared_word"))
        for model in models
    ]

    return _question(QuestionCode.WHICH_MODEL, choices)


# --- Shapes of the answer -------------------------------------------------------------------------


def _of_model(model: KnownModel, kind: Belongs, *, reasons: list[str]) -> ChoiceOut:
    return ChoiceOut(
        kind=kind,
        model_id=model.model_id,
        model_name=model.name,
        is_archived=model.is_archived,
        is_demo=model.is_demo,
        reasons=reasons,
    )


def _of_revision(
    model: KnownModel, ref: RevisionRef | None, kind: Belongs, reasons: list[str]
) -> ChoiceOut:
    choice = _of_model(model, kind, reasons=reasons)

    if ref is None:
        return choice

    return choice.model_copy(
        update={
            "part_id": ref.part_id,
            "part_name": ref.part_name,
            "revision_id": ref.revision_id,
            "revision_label": ref.revision_label,
        }
    )


def _question(code: QuestionCode, choices: list[ChoiceOut], *, suggest: bool = True) -> QuestionOut:
    return QuestionOut(
        code=code,
        is_required=True,
        suggested=_answer_of(choices[0]) if choices and suggest else None,
        choices=choices,
    )


def _answer_of(choice: ChoiceOut) -> BelongsTo:
    return BelongsTo(
        kind=choice.kind,
        model_id=choice.model_id,
        revision_id=choice.revision_id,
        part_id=choice.part_id,
        plate_id=choice.plate_id,
    )

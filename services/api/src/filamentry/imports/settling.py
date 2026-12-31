"""After a file is filed: the questions about its figures, the owner's answers, and the outcome.

Whether figures count is decided by the figures rule alone (``figure_views.py``); this only passes
on what the owner said and reads what came of it.
"""

import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.core.errors import ConflictError
from filamentry.imports import figure_answers, locks, manual
from filamentry.imports.applied import Applied
from filamentry.imports.contracts import (
    ChannelRequirement,
    EstimateState,
    FigureSetView,
    PlateRequirement,
)
from filamentry.imports.contracts_adding import (
    PlatePlace,
    ProjectChoice,
    QuestionCode,
    WaitingFor,
)
from filamentry.imports.figure_schemas import EstimateVerdictOut, FilamentChoiceModel
from filamentry.imports.figure_views import figure_sets
from filamentry.imports.models import Plate
from filamentry.imports.queries import load_requirements
from filamentry.imports.schemas import ChannelOut
from filamentry.imports.schemas_adding import (
    FiguresOut,
    ImportDraft,
    PlateOutcomeOut,
    QuestionOut,
    RevisionOutcomeOut,
)
from filamentry.imports.values import plate_key
from filamentry.library import service as library

type _Sets = Mapping[UUID, Sequence[FigureSetView]]


@dataclass(frozen=True)
class ModelBefore:
    """The plates, figures and revisions of the model before the file joined it."""

    sets: _Sets = field(default_factory=dict)
    revision_ids: frozenset[UUID] = frozenset()
    part_ids: frozenset[UUID] = frozenset()

    def key_of(self, plate: PlateRequirement) -> str:
        """The same in a review and when saving, where a new plate gets another ID."""
        if plate.plate_id in self.sets:
            return str(plate.plate_id)

        return f"new:{plate_key(plate.slicer_plate_id)}"


def model_before(session: Session, model_id: UUID | None) -> ModelBefore:
    if model_id is None:
        return ModelBefore()

    locks.check_model_is_there(session, model_id)
    plates = load_requirements(session, Plate.model_id == model_id)
    parts = library.model_context(session, model_id).parts

    return ModelBefore(
        sets=figure_sets(session, [plate.plate_id for plate in plates]),
        revision_ids=frozenset(
            ref.revision_id
            for part in parts
            for revision in part.revisions
            for ref in revision.refs
        ),
        part_ids=frozenset(part.part_id for part in parts),
    )


@dataclass
class _Now:
    """The plates as they are after the last answer."""

    session: Session
    model_id: UUID
    file_ids: frozenset[UUID]
    plates: list[PlateRequirement] = field(default_factory=list)
    sets: _Sets = field(default_factory=dict)

    def read(self) -> None:
        self.session.flush()
        self.plates = load_requirements(self.session, Plate.model_id == self.model_id)
        self.sets = figure_sets(self.session, [plate.plate_id for plate in self.plates])

    def brought(self, plate_id: UUID) -> list[FigureSetView]:
        """The figures that these files gave the plate."""
        return [
            one
            for one in self.sets[plate_id]
            if one.summary.model_file_id in self.file_ids or self.file_ids & set(one.more_file_ids)
        ]


@dataclass(frozen=True)
class Settled:
    plates: list[PlateOutcomeOut]
    revisions: list[RevisionOutcomeOut]
    tick_basis: str
    ticks_cleared: bool


def settle(
    session: Session,
    actor: Actor,
    draft: ImportDraft,
    applied: Applied,
    before: ModelBefore,
    *,
    tick_basis: str | None,
) -> Settled:
    """``tick_basis``: what the plates looked like when the owner ticked them."""
    if applied.model_id is None:
        return Settled([], [], "", False)

    file_ids = frozenset(one.model_file_id for one in applied.filed if one.model_file_id)
    now = _Now(session, applied.model_id, file_ids)
    now.read()
    _settle_project(actor, draft, applied, now)
    _type_estimates(actor, draft, now, before)
    _settle_shape(actor, draft, applied, now, before)
    basis = _tick_basis(now, before)
    is_changed = bool(draft.ticks) and tick_basis is not None and tick_basis != basis
    _settle_ticks(actor, draft, applied, now, before, is_changed=is_changed)
    _settle_choices(actor, draft, applied, now, before)

    return Settled(
        plates=[_outcome(plate, now, applied, before) for plate in now.plates],
        revisions=_revisions(session, applied.model_id, before),
        tick_basis=basis,
        ticks_cleared=is_changed,
    )


# --- "Which one is your project now?" -------------------------------------------------------------


def _settle_project(actor: Actor, draft: ImportDraft, applied: Applied, now: _Now) -> None:
    asked = [
        (plate, question)
        for plate in now.plates
        for question in plate.project_questions
        if question.new_file_id in now.file_ids
    ]

    if not asked:
        return

    plate, question = asked[0]
    applied.questions.append(
        QuestionOut(
            code=QuestionCode.WHICH_PROJECT,
            is_required=True,
            plates=[str(one.plate_id) for one, _ in asked],
            here_file_id=question.here_file_id,
        )
    )

    if draft.which_project is None:
        applied.waiting_for.add(WaitingFor.ANSWER)
    elif draft.which_project is not ProjectChoice.LATER:
        figure_answers.answer_project(
            now.session,
            actor,
            plate.plate_id,
            question.new_file_id,
            is_new_file=draft.which_project is ProjectChoice.NEW,
        )
        now.read()


# --- Typed figures --------------------------------------------------------------------------------


def _type_estimates(actor: Actor, draft: ImportDraft, now: _Now, before: ModelBefore) -> None:
    for typed in draft.estimates:
        plate = _plate_called(typed.plate, now, before)
        manual.set_manual_estimate(
            now.session,
            actor,
            plate.plate_id,
            channels=[ChannelRequirement(**one.model_dump()) for one in typed.channels],
            total_grams=None,
            duration_s=typed.duration_s,
            not_used=typed.not_used,
            grams_include_waste=typed.grams_include_waste,
        )

    if draft.estimates:
        now.read()


def _plate_called(name: str, now: _Now, before: ModelBefore) -> PlateRequirement:
    for plate in now.plates:
        if name == before.key_of(plate) or plate_key(name) == plate_key(plate.slicer_plate_id):
            return plate

    raise ConflictError("This plate is gone. Look at the estimates again.", code="plate_gone")


# --- "Is this the shape you sliced?" --------------------------------------------------------------


def _settle_shape(
    actor: Actor, draft: ImportDraft, applied: Applied, now: _Now, before: ModelBefore
) -> None:
    """Only for figures that got a shape through this file; an older open question stays."""
    asked_before = {
        one.summary.estimate_id for sets in before.sets.values() for one in sets if one.asks_shape
    }
    asked = [
        (plate, one)
        for plate in now.plates
        for one in now.sets[plate.plate_id]
        if one.asks_shape and one.summary.estimate_id not in asked_before
    ]

    if not asked:
        return

    applied.questions.append(
        QuestionOut(
            code=QuestionCode.SHAPE_SLICED,
            is_required=True,
            plates=list(dict.fromkeys(before.key_of(plate) for plate, _ in asked)),
        )
    )

    if draft.shape_sliced is None:
        applied.waiting_for.add(WaitingFor.ANSWER)
        return

    for _, one in asked:
        figure_answers.answer_shape(now.session, actor, one.summary.estimate_id, draft.shape_sliced)

    now.read()


# --- "I sliced the plate as it is now" ------------------------------------------------------------


def _unconfirmed(now: _Now) -> list[tuple[PlateRequirement, FigureSetView]]:
    return [
        (plate, one)
        for plate in now.plates
        for one in now.brought(plate.plate_id)
        if one.verdict.state is EstimateState.NOT_CONFIRMED and one.shape_not_checked
    ]


def _tick_basis(now: _Now, before: ModelBefore) -> str:
    """The plates that can be ticked, with their project and what was compared."""
    shown = []

    for plate, one in _unconfirmed(now):
        project = plate.project.model_file_id if plate.project else None
        is_known = project is not None and project not in now.file_ids
        copies = sorted((str(part.revision_id), part.copies) for part in plate.contents)
        shown.append(
            (
                before.key_of(plate),
                repr(one.verdict),
                str(project) if is_known else None,
                # The revisions of a new plate are new in every review.
                copies if plate.plate_id in before.sets else [number for _, number in copies],
            )
        )

    return hashlib.sha256(repr(shown).encode()).hexdigest()[:32]


def _settle_ticks(
    actor: Actor,
    draft: ImportDraft,
    applied: Applied,
    now: _Now,
    before: ModelBefore,
    *,
    is_changed: bool,
) -> None:
    open_sets = _unconfirmed(now)

    if not open_sets:
        return

    applied.questions.append(
        QuestionOut(
            code=QuestionCode.TICK_SLICED_AS_NOW,
            is_required=False,
            plates=[before.key_of(plate) for plate, _ in open_sets],
        )
    )

    if is_changed:
        return

    ticked = [one for plate, one in open_sets if before.key_of(plate) in draft.ticks]

    if ticked:
        figure_answers.confirm_figures(
            now.session,
            actor,
            [one.summary.estimate_id for one in ticked],
            ".".join(one.outcome_key for one in ticked),
        )
        now.read()


# --- "Which estimate counts" ----------------------------------------------------------------------


def _settle_choices(
    actor: Actor, draft: ImportDraft, applied: Applied, now: _Now, before: ModelBefore
) -> None:
    asked = [(plate, choice) for plate in now.plates for choice in plate.choices]

    if not asked:
        return

    keys = [before.key_of(plate) for plate, _ in asked]
    applied.questions.append(
        QuestionOut(code=QuestionCode.KEEP_OR_NEW_FIGURES, is_required=False, plates=keys)
    )

    for (_, choice), key in zip(asked, keys, strict=True):
        if key in draft.use_new_figures:
            manual.accept_estimate(now.session, actor, choice.new_id)
        elif key in draft.keep_figures:
            manual.accept_estimate(now.session, actor, choice.there_id)

    now.read()


# --- The outcome ----------------------------------------------------------------------------------


def _outcome(
    plate: PlateRequirement, now: _Now, applied: Applied, before: ModelBefore
) -> PlateOutcomeOut:
    sets = now.sets[plate.plate_id]
    in_use = _in_use(sets)
    brought = next(iter(now.brought(plate.plate_id)), None)
    shown = brought or in_use
    is_new = plate.plate_id not in before.sets
    file_plates = {one.id for one in applied.plate_of_number.values()}

    if is_new and not applied.is_new_model:
        place = PlatePlace.NEW_PLATE
    elif brought is None:
        place = PlatePlace.KEPT
    else:
        place = PlatePlace.IN_USE if brought.summary.place == "in_use" else PlatePlace.BESIDE

    return PlateOutcomeOut(
        key=before.key_of(plate),
        plate_id=None if is_new else plate.plate_id,
        number=plate.slicer_plate_id,
        name=plate.name,
        is_in_file=plate.plate_id in file_plates or brought is not None,
        place=place,
        before=_figures_out(_in_use(before.sets.get(plate.plate_id, ()))),
        after=_figures_out(brought if brought is not None and brought is not in_use else in_use),
        verdict=EstimateVerdictOut.model_validate(shown.verdict) if shown else None,
        shape_not_checked=shown.shape_not_checked if shown else False,
        colour_change_waste=shown.colour_change_waste if shown else None,
        for_filaments=(
            [FilamentChoiceModel.model_validate(one) for one in shown.summary.for_filaments]
            if shown and shown.summary.for_filaments is not None
            else None
        ),
        becomes_project=plate.project is not None and plate.project.model_file_id in now.file_ids,
    )


def _in_use(sets: Sequence[FigureSetView]) -> FigureSetView | None:
    return next((one for one in sets if one.summary.place == "in_use"), None)


def _figures_out(one: FigureSetView | None) -> FiguresOut | None:
    if one is None:
        return None

    return FiguresOut(
        total_grams=one.total_grams,
        channels=[ChannelOut.model_validate(line) for line in one.channels],
        duration_s=one.duration_s,
        state=one.verdict.state,
    )


def _revisions(session: Session, model_id: UUID, before: ModelBefore) -> list[RevisionOutcomeOut]:
    in_use = {part.part_id: part.best_revision for part in library.parts_of(session, model_id)}
    found = []

    for part in library.model_context(session, model_id).parts:
        best = in_use.get(part.part_id)
        found += [
            RevisionOutcomeOut(
                part_name=part.name,
                label=revision.ref.revision_label,
                is_new_part=part.part_id not in before.part_ids,
                is_in_use=best is not None and best.revision_id == revision.ref.revision_id,
                in_use_label=best.revision_label if best else None,
            )
            for revision in part.revisions
            if revision.ref.revision_id not in before.revision_ids
        ]

    return found

"""The page of one model in one answer, and deleting a revision (D2).

The library knows nearly all of it. Added here is what needs the plates, the prints that run or
wait for a result, and the plan.
"""

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.catalogue.prints import printing_now
from filamentry.catalogue.schemas_model import (
    EstimatedGrams,
    ModelPage,
    PageAction,
    PageRevision,
    PrintButton,
    ReasonCode,
    RevisionPlates,
)
from filamentry.catalogue.typed_colours import typed_filaments
from filamentry.core.errors import ConflictError, NotFoundError
from filamentry.core.signals import Provenance
from filamentry.imports import service as imports
from filamentry.imports.contracts import PlateRequirement
from filamentry.library import service as library
from filamentry.library.contracts import Filament
from filamentry.library.schemas_page import (
    LibraryModelPage,
    MaterialOrigin,
    MaterialOut,
    RevisionCard,
)
from filamentry.library.shape_files import ShapeFilesAsked
from filamentry.planner import service as planner
from filamentry.printer import service as printer
from filamentry.printer import views
from filamentry.printer.contracts import PrintEnd


def model_page(session: Session, model_id: UUID, rev: str | None = None) -> ModelPage:
    found = library.model_page(session, model_id, rev)
    plates = imports.plates_for_model(session, model_id)
    prints = _open_prints(session)
    planned = planner.planned_revisions(session, [one.id for one in found.revisions])
    cards = [_card(one, plates, prints, planned) for one in found.revisions]
    shown = next((one for one in cards if one.id == found.shown), None)

    return ModelPage(
        **found.model_dump(exclude={"revisions", "material"}),
        active_manual=[
            view
            for view in views.attempt_views(session, printer.running_manual(session))
            if view.model_id == model_id
        ],
        revisions=cards,
        material=_from_slicer(plates, shown) or found.material or _as_typed(session, plates, shown),
        can={
            PageAction.PRINT_AGAIN: _why_not_print(found, shown),
            PageAction.ARCHIVE: _why_not_archive(session, model_id),
            PageAction.DELETE_REVISION: (
                ReasonCode(shown.delete_refusal)
                if shown and shown.delete_refusal
                else None
                if shown
                else ReasonCode.NO_REVISION
            ),
        },
        button=_button(found),
    )


def answer_shape_files(session: Session, asked: ShapeFilesAsked) -> None:
    """The newest file with the shape of each revision. The library may not ask ``imports``."""
    for revision_id, shape in imports.shapes_of(session, asked.revision_ids).items():
        if shape.model_file_ids:
            asked.found[revision_id] = shape.model_file_ids[-1]


# --- Plates ---------------------------------------------------------------------------------------


def plates_with(plates: Sequence[PlateRequirement], revision_id: UUID) -> list[PlateRequirement]:
    return [
        plate
        for plate in plates
        if any(content.revision_id == revision_id for content in plate.contents)
    ]


def estimated_grams(plates: Sequence[PlateRequirement]) -> EstimatedGrams:
    """Only figures that count are added up. The colours of a plain .gcode never are."""
    grams = [
        plate.total_grams if imports.counts(plate) and plate.colour_change_waste is None else None
        for plate in plates
    ]
    known = [one for one in grams if one is not None]

    return EstimatedGrams(
        known_g=sum(known, Decimal(0)) if known else None, is_complete=len(known) == len(grams)
    )


def _from_slicer(
    plates: Sequence[PlateRequirement], shown: RevisionCard | None
) -> MaterialOut | None:
    if shown is None:
        return None

    filaments = dict.fromkeys(
        Filament(channel.material, channel.colour_name, channel.colour_hex)
        for plate in plates_with(plates, shown.id)
        if plate.estimate_provenance is Provenance.SLICER
        for channel in plate.channels
        if channel.material or channel.colour_name
    )

    if not filaments:
        return None

    return MaterialOut(
        filaments=list(filaments),
        origin=MaterialOrigin.SLICER,
        revision_label=shown.label,
    )


def _as_typed(
    session: Session, plates: Sequence[PlateRequirement], shown: RevisionCard | None
) -> MaterialOut | None:
    """When nothing else is known: what the owner typed with the grams."""
    if shown is None:
        return None

    filaments = typed_filaments(session, plates_with(plates, shown.id))

    if not filaments:
        return None

    return MaterialOut(
        filaments=filaments, origin=MaterialOrigin.ENTERED, revision_label=shown.label
    )


# --- What is possible -----------------------------------------------------------------------------


@dataclass(frozen=True)
class _OpenPrints:
    """The revisions in prints that the library wasn't told about yet."""

    running: frozenset[UUID]
    waiting: frozenset[UUID]  # ended, without a result


def _open_prints(session: Session) -> _OpenPrints:
    running: set[UUID] = set()
    waiting: set[UUID] = set()

    for one in printer.unsettled_prints(session):
        (waiting if one.end is PrintEnd.ENDED else running).update(one.revision_ids)

    return _OpenPrints(frozenset(running), frozenset(waiting))


def _deletion_refusal(
    revision_id: UUID, known: str | None, prints: _OpenPrints, planned: Collection[UUID]
) -> ReasonCode | None:
    """``known`` is what the library says. The first reason counts: prints, the plan, the last."""
    if known == ReasonCode.HAS_PRINTS or revision_id in prints.waiting:
        return ReasonCode.HAS_PRINTS

    if revision_id in prints.running:
        return ReasonCode.PRINTING_NOW

    if revision_id in planned:
        return ReasonCode.PLANNED

    return ReasonCode(known) if known else None


def _card(
    card: RevisionCard,
    plates: Sequence[PlateRequirement],
    prints: _OpenPrints,
    planned: Collection[UUID],
) -> PageRevision:
    own_plates = plates_with(plates, card.id)
    several = None

    if len(own_plates) > 1:
        several = RevisionPlates(count=len(own_plates), grams=estimated_grams(own_plates))

    values = card.model_dump(exclude={"delete_refusal"})

    return PageRevision(
        **values,
        delete_refusal=_deletion_refusal(card.id, card.delete_refusal, prints, planned),
        plates=several,
    )


def _why_not_print(page: LibraryModelPage, shown: RevisionCard | None) -> ReasonCode | None:
    if page.parts is not None:
        return ReasonCode.SEVERAL_PARTS

    if page.model.is_archived:
        return ReasonCode.ARCHIVED

    if shown is None:
        return ReasonCode.NO_REVISION

    # A file of the whole model can also be the one to print.
    return None if shown.has_file or shown.view_file_id else ReasonCode.NO_FILE


def _why_not_archive(session: Session, model_id: UUID) -> ReasonCode | None:
    if printing_now(session, [model_id]):
        return ReasonCode.PRINTING_NOW

    return ReasonCode.PLANNED if planner.plan_facts(session, [model_id]) else None


def _button(page: LibraryModelPage) -> PrintButton | None:
    """The same rule as in the library (D1): a good print makes it "again"."""
    if page.parts is not None:
        return None

    return PrintButton.PRINT_AGAIN if page.has_good_print else PrintButton.PLAN_A_PRINT


# --- Deleting a revision --------------------------------------------------------------------------

_REFUSALS = {
    ReasonCode.HAS_PRINTS: "This revision has prints, so it stays.",
    ReasonCode.PRINTING_NOW: "It's printing now. Delete it when the print is done.",
    ReasonCode.PLANNED: "It's in your plan. Take it out first.",
}


def delete_revision(session: Session, actor: Actor, revision_id: UUID) -> None:
    """Refused while a print or the plan uses it. The library refuses the other reasons."""
    ref = library.revision_refs(session, [revision_id]).get(revision_id)

    if ref is None:
        raise NotFoundError("This revision does not exist.")

    # A print that is linked to it in between waits until this is done.
    library.lock_models_of_prints(session, model_ids=[ref.model_id])
    printer.hold_running_contents(session)
    refusal = _deletion_refusal(
        revision_id, None, _open_prints(session), planner.planned_revisions(session, [revision_id])
    )

    if refusal is not None:
        raise ConflictError(_REFUSALS[refusal], code=refusal)

    library.delete_revision(session, actor, revision_id)

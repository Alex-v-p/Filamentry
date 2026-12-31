"""The rows with a small picture: "Filament needed" and the sections of "Fits filament on hand"."""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import replace
from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.catalogue.address import CatalogueView
from filamentry.catalogue.browsing import Browser
from filamentry.catalogue.gram_filter import (
    PlateGrams,
    matching_plates,
    unknown_plates,
    without_material,
)
from filamentry.catalogue.schemas import (
    CheckedAgain,
    FitRow,
    FitsAnswer,
    GramRow,
    GramsAnswer,
    ModelRow,
)
from filamentry.imports.contracts import EstimateState
from filamentry.library import service as library
from filamentry.library.saved_filters import SavedSort, SpoolScope
from filamentry.library.schemas_browse import ModelSummary
from filamentry.planner import service as planner
from filamentry.planner.contracts import (
    CannotJudgeCode,
    MaterialState,
    MaterialVerdict,
    ModelNeeds,
    PlannedPlate,
)
from filamentry.planner.engine.reserve import reserve_grams


def _model_rows(session: Session, model_ids: Collection[UUID]) -> dict[UUID, ModelRow]:
    found = library.model_summaries(session, list(model_ids)) if model_ids else []

    return {model.id: _model_row(model) for model in found}


def _model_row(model: ModelSummary) -> ModelRow:
    return ModelRow(
        id=model.id,
        name=model.name,
        is_demo=model.is_demo,
        favourite=model.favourite,
        preview_state=model.preview_state,
        preview_file_id=model.preview_file_id,
        needed_parts=model.standing.needed_parts,
        good_prints=model.standing.good_prints,
        has_file=model.standing.has_file,
    )


# --- "Fits filament on hand" ----------------------------------------------------------------------


def fits(session: Session, view: CatalogueView) -> FitsAnswer:
    """The other filters narrow all three sections."""
    browser = Browser(session)
    others = view.model_copy(update={"fits_on_hand": None})
    # By last opened.
    asked = browser.passes_own(others, browser.candidates(others))
    verdicts = browser.verdicts(asked, loaded_only=view.loaded_only)
    models = _model_rows(session, verdicts)

    in_order = browser.ranking(view.model_copy(update={"fits_on_hand": SpoolScope.FREE})).model_ids

    def section(state: MaterialState) -> list[UUID]:
        """The search words are judged within each section."""
        in_state = [one for one in asked if one in verdicts and verdicts[one].state is state]

        return browser.worded(others, in_state)

    cannot_judge = section(MaterialState.CANNOT_JUDGE)
    # Those that a print holds up come first; ``sorted`` keeps the others by last opened.
    cannot_judge = sorted(cannot_judge, key=lambda one: not _waits_for_print(verdicts[one]))

    def rows(model_ids: Sequence[UUID]) -> list[FitRow]:
        return [FitRow(model=models[one], verdict=verdicts[one]) for one in model_ids]

    return FitsAnswer(
        fits=rows([one for one in in_order if one in verdicts]),
        cannot_judge=rows(cannot_judge),
        does_not_fit=rows(section(MaterialState.DOES_NOT_FIT)),
    )


def _waits_for_print(verdict: MaterialVerdict) -> bool:
    return verdict.reason is not None and verdict.reason.code is CannotJudgeCode.SPOOL_IN_USE


def check_again(session: Session, model_ids: Sequence[UUID], *, loaded_only: bool) -> CheckedAgain:
    verdicts = planner.check_models(session, model_ids, loaded_only=loaded_only)

    return CheckedAgain(verdicts=[verdicts[one] for one in model_ids if one in verdicts])


# --- "Filament needed" ----------------------------------------------------------------------------


def grams(session: Session, view: CatalogueView) -> GramsAnswer:
    """One row per model, for its plate that needs the least of the chosen filament.

    A model stands in one section only. Without a limit there is nothing to list.
    """
    if view.max_grams is None:
        return GramsAnswer(matches=[], no_estimate=[], material_unknown=[])

    browser = Browser(session)
    matched = browser.ranking(view).model_ids
    # Whether these fit isn't known, so "Can't tell" has nothing to say about them either.
    others = view.model_copy(update={"fits_on_hand": None, "max_grams": None})
    candidates = browser.candidates(view)
    judged = set(browser.passes_own(others, candidates))
    needs = browser.needs(candidates)
    under_limit = {one for one in needs if matching_plates(needs[one], view)}
    rest = [one for one in candidates if one in judged and one in needs and one not in under_limit]
    # The models that have this filament, whether or not a plate says so.
    has_filament = set(browser.candidates(others))

    found = {one: matching_plates(needs[one], view) for one in matched}
    unknown = {
        one: unknown_plates(needs[one], view)
        for one in rest
        if unknown_plates(needs[one], view)
        or (one in has_filament and _has_plate_without_figures(needs[one]))
    }
    no_material = {
        one: plates
        for one in rest
        if one not in unknown and (plates := without_material(needs[one], view))
    }

    # The search words are judged within each section.
    unknown = _worded(browser, view, unknown)
    no_material = _worded(browser, view, no_material)

    builder = _GramRows(browser, view, needs, [*found, *unknown, *no_material])
    matches = builder.rows(found)

    if view.sort in (None, SavedSort.LEAST_FILAMENT):
        matches.sort(key=lambda row: row.grams or Decimal(0), reverse=view.reverse)

    return GramsAnswer(
        matches=matches,
        no_estimate=builder.rows(unknown),
        material_unknown=builder.rows(no_material),
    )


def _worded(
    browser: Browser, view: CatalogueView, found: Mapping[UUID, list[PlateGrams]]
) -> dict[UUID, list[PlateGrams]]:
    return {one: found[one] for one in browser.worded(view, list(found))}


def _has_plate_without_figures(needs: ModelNeeds) -> bool:
    """Something of the model has no grams, and no filament either that could rule it out."""
    without = [plate for plate in needs.plates if not plate.filaments]

    return bool(without or needs.parts_on_no_plate) or not needs.plates


class _GramRows:
    def __init__(
        self,
        browser: Browser,
        view: CatalogueView,
        needs: Mapping[UUID, ModelNeeds],
        model_ids: Sequence[UUID],
    ) -> None:
        self._spool_check = browser.spool_check
        self._loaded_only = view.loaded_only and view.fits_on_hand is not None
        self._needs = needs
        self._models = _model_rows(browser.session, model_ids)
        self._planned: dict[UUID, PlannedPlate] = {}

        for facts in planner.plan_facts(browser.session, model_ids).values():
            for plate in facts.plates:
                # The first of several prints is the next one.
                self._planned.setdefault(plate.plate_id, plate)

    def rows(self, found: Mapping[UUID, Sequence[PlateGrams]]) -> list[GramRow]:
        verdicts = self._on_spools(found)

        return [
            self._row(model_id, plates, verdicts.get(model_id))
            for model_id, plates in found.items()
        ]

    def _on_spools(
        self, found: Mapping[UUID, Sequence[PlateGrams]]
    ) -> Mapping[UUID, MaterialVerdict]:
        """What the grams of the shown plate mean for the spools, by the same rules as the filter.

        An old or unconfirmed estimate says nothing about the spools.
        """
        asked = [
            self._needs[model_id].only(replace(plates[0].plate, filaments=plates[0].filaments))
            for model_id, plates in found.items()
            if plates
            and plates[0].grams is not None
            and plates[0].plate.estimate_state in (None, EstimateState.CURRENT)
        ]
        verdicts = self._spool_check.verdicts(asked, loaded_only=self._loaded_only)

        return {verdict.model_id: verdict for verdict in verdicts}

    def _row(
        self, model_id: UUID, plates: Sequence[PlateGrams], verdict: MaterialVerdict | None
    ) -> GramRow:
        shown = plates[0] if plates else None
        filaments = shown.filaments if shown else ()
        only = filaments[0] if len(filaments) == 1 else None
        reserves = [reserve_grams(one.grams) for one in filaments]
        known = [one for one in reserves if one is not None]

        return GramRow(
            model=self._models[model_id],
            plate=shown.plate.plate if shown else None,
            plates_total=len(self._needs[model_id].plates),
            more_matching_plates=max(len(plates) - 1, 0),
            material=only.material if only else None,
            colour_name=only.colour_name if only else None,
            grams=shown.grams if shown else None,
            source=shown.plate.source if shown else None,
            estimate_state=shown.plate.estimate_state if shown else None,
            waste_missing=shown is not None and shown.plate.waste_missing,
            # Per colour, because every colour has its own spare.
            reserve_g=sum(known, Decimal(0)) if known and len(known) == len(reserves) else None,
            on_spools=verdict,
            planned=(
                self._planned.get(shown.plate.plate.plate_id)
                if shown is not None and shown.plate.plate is not None
                else None
            ),
        )

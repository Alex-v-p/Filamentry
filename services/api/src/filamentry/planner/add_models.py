"""The list of models that can be added to the plan."""

from collections.abc import Sequence
from dataclasses import replace
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.imports import service as imports
from filamentry.imports.contracts import EstimateState, PlateRequirement
from filamentry.library import service as library
from filamentry.library.contracts import LibraryQuery, LibrarySort, PartKind
from filamentry.library.schemas_browse import ModelSummary
from filamentry.planner import service as planner
from filamentry.planner.builds.wanted import select_copies
from filamentry.planner.contracts import MaterialState, MaterialVerdict, ModelNeeds, PlateNeed
from filamentry.planner.engine.parts import PartNeed
from filamentry.planner.models import ProjectPlateRow, ProjectRow, QueueRow
from filamentry.planner.schemas_builds import AddModelsFilter, ModelsToAdd, ModelToAdd
from filamentry.planner.schemas_plan import SpoolInPlan
from filamentry.spools import service as spools


def models_to_add(
    session: Session, *, search: str, chosen: AddModelsFilter, limit: int, offset: int
) -> ModelsToAdd:
    """Newest first, without archived ones. The counts follow the search and not the filter."""
    query = LibraryQuery(text=search.strip() or None, sort=LibrarySort.ADDED)
    found = library.ranked_models(session, query).model_ids
    needs = planner.model_needs(session, found)
    # As in Add models, use the newest open build. Older projects can lack a queue row.
    in_plan: dict[UUID, UUID | None] = {}
    for model_id, queue_id in session.execute(
        select(ProjectRow.model_id, QueueRow.id)
        .outerjoin(QueueRow, QueueRow.id == ProjectRow.id)
        .where(ProjectRow.model_id.in_(list(needs)), ProjectRow.state == "open")
        .order_by(ProjectRow.created_at, ProjectRow.id)
    ):
        in_plan[model_id] = queue_id
    plates = imports.plate_requirements(
        session,
        [plate.plate.plate_id for model in needs.values() for plate in model.plates if plate.plate],
    )
    _preview(session, needs, plates, in_plan)
    estimated = [one for one in found if one in needs and has_estimate(needs[one])]
    # Only these can fit: without an estimate nobody knows what a model takes.
    verdicts = _verdicts(session, [needs[one] for one in estimated])
    fitting = [one for one in estimated if _state_of(verdicts[one]) is MaterialState.FITS]
    shown = {
        AddModelsFilter.ALL: list(found),
        AddModelsFilter.HAS_ESTIMATE: estimated,
        AddModelsFilter.FITS_FILAMENT: fitting,
    }[chosen]

    return ModelsToAdd(
        items=_items(
            session, shown[offset : offset + limit], needs, verdicts, plates, set(in_plan)
        ),
        total=len(shown),
        limit=limit,
        offset=offset,
        all=len(found),
        has_estimate=len(estimated),
        fits_filament=len(fitting),
    )


def _preview(
    session: Session,
    needs: dict[UUID, ModelNeeds],
    plates: dict[UUID, PlateRequirement],
    in_plan: dict[UUID, UUID | None],
) -> None:
    """Choose one set before filtering or totalling. Existing builds keep their own choices."""
    by_project = {project: model for model, project in in_plan.items() if project}
    copies_by_model: dict[UUID, dict[UUID, int]] = {model: {} for model in by_project.values()}
    if by_project:
        for row in session.scalars(
            select(ProjectPlateRow).where(
                ProjectPlateRow.project_id.in_(list(by_project)),
                ProjectPlateRow.is_removed.is_(False),
            )
        ):
            copies_by_model[by_project[row.project_id]][row.plate_id] = row.copies

    parts = library.parts_of_models(session, needs.keys() - in_plan.keys())
    refs = library.revision_refs(
        session, sorted({item.revision_id for plate in plates.values() for item in plate.contents})
    )
    part_ids = {key: ref.part_id for key, ref in refs.items() if not ref.is_deleted}
    for model_id, model_parts in parts.items():
        model = needs[model_id]
        requested = [
            PartNeed(str(part.part_id), part.quantity, part.kind)
            for part in model_parts
            if part.best_revision and part.kind != PartKind.OPTIONAL
        ]
        offers = [
            plates[p.plate.plate_id] for p in model.plates if p.plate and p.plate.plate_id in plates
        ]
        copies = select_copies(requested, offers, part_ids)
        if len(model_parts) == 1 and requested:
            for offer in offers:
                copies.setdefault(offer.plate_id, 1)
        copies_by_model[model_id] = copies

    for model_id, copies in copies_by_model.items():
        model = needs[model_id]
        needs[model_id] = replace(
            model,
            plates=tuple(
                replace(p, times=copies[p.plate.plate_id])
                for p in model.plates
                if p.plate and p.plate.plate_id in copies
            ),
        )


def has_estimate(needs: ModelNeeds) -> bool:
    """Every plate has current figures. The grams of the last print are no estimate."""
    return bool(needs.plates) and all(
        one.plate is not None and one.estimate_state is EstimateState.CURRENT
        for one in needs.plates
    )


def _verdicts(session: Session, needs: Sequence[ModelNeeds]) -> dict[UUID, list[MaterialVerdict]]:
    """Per plate, each looked at alone (D5, "K31 list")."""
    asked = [(one, plate) for one in needs for plate in one.plates]
    answers = planner.check_needs(
        session, [one.only(plate) for one, plate in asked], loaded_only=False
    )
    found: dict[UUID, list[MaterialVerdict]] = {one.model_id: [] for one in needs}

    for (one, _), verdict in zip(asked, answers, strict=True):
        found[one.model_id].append(verdict)

    return found


def _state_of(verdicts: Sequence[MaterialVerdict]) -> MaterialState:
    states = {one.state for one in verdicts}

    if states == {MaterialState.FITS}:
        return MaterialState.FITS

    if MaterialState.DOES_NOT_FIT in states:
        return MaterialState.DOES_NOT_FIT

    return MaterialState.CANNOT_JUDGE


def _items(
    session: Session,
    model_ids: Sequence[UUID],
    needs: dict[UUID, ModelNeeds],
    verdicts: dict[UUID, list[MaterialVerdict]],
    plates: dict[UUID, PlateRequirement],
    in_plan: set[UUID],
) -> list[ModelToAdd]:
    models = {one.id: one for one in library.model_summaries(session, model_ids)}
    items = []

    for model_id in model_ids:
        model = models.get(model_id)

        if model is None or model_id not in needs:
            continue

        items.append(
            _item(
                model,
                needs[model_id],
                plates,
                verdicts.get(model_id, []),
                is_in_plan=model_id in in_plan,
                spool=_spool_of(session, verdicts.get(model_id, [])),
            )
        )

    return items


def _item(
    model: ModelSummary,
    needs: ModelNeeds,
    plates: dict[UUID, PlateRequirement],
    verdicts: Sequence[MaterialVerdict],
    *,
    is_in_plan: bool,
    spool: SpoolInPlan | None,
) -> ModelToAdd:
    known = [one for one in needs.plates if one.plate is not None and one.plate.plate_id in plates]
    why_not = None if known else "no_plates" if needs.has_file else "no_file"

    return ModelToAdd(
        model_id=model.id,
        name=model.name,
        is_demo=model.is_demo,
        is_in_plan=is_in_plan,
        has_several_parts=not model.is_simple,
        plates=sum(one.times for one in known),
        can_be_added=why_not is None,
        why_not=why_not,
        grams=_grams(known),
        duration_s=_duration(known, plates),
        estimate_state=_estimate_state(known),
        fits=_state_of(verdicts),
        spool=spool,
        added_at=model.added_at,
    )


def _grams(plates: Sequence[PlateNeed]) -> Decimal | None:
    """Unknown as soon as one plate has no current figures: a part of a total says nothing."""
    grams = [
        one.total_g * one.times
        for one in plates
        if one.total_g is not None and one.estimate_state is EstimateState.CURRENT
    ]

    return sum(grams, Decimal(0)) if plates and len(grams) == len(plates) else None


def _duration(
    plates: Sequence[PlateNeed], requirements: dict[UUID, PlateRequirement]
) -> int | None:
    total = 0

    for one in plates:
        assert one.plate is not None  # noqa: S101 - the caller left those out
        duration_s = requirements[one.plate.plate_id].duration_s

        if duration_s is None or one.estimate_state is not EstimateState.CURRENT:
            return None

        total += duration_s * one.times

    return total if plates else None


def _estimate_state(plates: Sequence[PlateNeed]) -> EstimateState | None:
    """The first state that isn't current, else current. None: a plate has no figures."""
    states = [one.estimate_state for one in plates]

    if not states or None in states:
        return None

    return next((one for one in states if one is not EstimateState.CURRENT), EstimateState.CURRENT)


def _spool_of(session: Session, verdicts: Sequence[MaterialVerdict]) -> SpoolInPlan | None:
    """The spool that a model with one plate can print from."""
    if len(verdicts) != 1 or verdicts[0].least_left is None:
        return None

    ref = verdicts[0].least_left.spool
    [stock] = spools.list_stock(session, [ref.spool_id])

    return SpoolInPlan(
        spool_id=ref.spool_id, label=ref.label, code=ref.code, colour_hex=stock.colour_hex
    )

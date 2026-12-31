"""What fills in on the tiles after the list itself: prints, plan, filament and files."""

import logging
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.catalogue.gram_filter import total_needed
from filamentry.catalogue.prints import models_of_prints
from filamentry.catalogue.schemas import (
    FactGroup,
    FactState,
    FilamentFacts,
    FileFacts,
    ModelFacts,
    NeededGrams,
    PrintFacts,
    RunningPrint,
)
from filamentry.core.signals import Reading, SignalState
from filamentry.imports import service as imports
from filamentry.planner import service as planner
from filamentry.planner.contracts import GramsSource, ModelNeeds, PieceFacts, PlanFacts
from filamentry.printer import service as printer
from filamentry.printer.contracts import PrintEnd

logger = logging.getLogger(__name__)

# The best first, so that a total says what its least certain part is.
_SOURCES = list(GramsSource)


def facts(session: Session, model_ids: Sequence[UUID]) -> list[ModelFacts]:
    """In the asked order. A group that can't be read leaves the others as they are."""
    model_ids = list(dict.fromkeys(model_ids))
    prints = _group(session, "prints", lambda: _prints(session, model_ids))
    plan = _group(session, "plan", lambda: planner.plan_facts(session, model_ids))
    pieces = _group(session, "pieces", lambda: planner.piece_facts(session, model_ids))
    filament = _group(session, "filament", lambda: _filament(session, model_ids))
    files = _group(session, "files", lambda: _files(session, model_ids))

    return [
        ModelFacts(
            model_id=one,
            prints=FactGroup[PrintFacts](**_of(prints, one)),
            plan=FactGroup[PlanFacts](**_of(plan, one)),
            pieces=FactGroup[PieceFacts](**_of(pieces, one)),
            filament=FactGroup[FilamentFacts](**_of(filament, one)),
            files=FactGroup[FileFacts](**_of(files, one)),
        )
        for one in model_ids
    ]


def _group[T](
    session: Session, name: str, read: Callable[[], Mapping[UUID, T]]
) -> Mapping[UUID, T] | None:
    """None when it failed. Its own savepoint, so that a failed query doesn't end the others."""
    try:
        with session.begin_nested():
            return read()
    except Exception:  # the page shows "Status unknown" for this group only
        logger.exception("The %s of the tiles could not be read", name)

        return None


def _of[T](group: Mapping[UUID, T] | None, model_id: UUID) -> dict[str, object]:
    if group is None:
        return {"state": FactState.UNAVAILABLE, "value": None}

    return {"state": FactState.READY, "value": group.get(model_id)}


# --- The groups -----------------------------------------------------------------------------------


def _prints(session: Session, model_ids: Sequence[UUID]) -> dict[UUID, PrintFacts]:
    active = {one.attempt_id: one for one in printer.active_attempts(session)}
    prints = printer.unsettled_prints(session)
    models = models_of_prints(session, prints)
    running: dict[UUID, RunningPrint] = {}
    to_confirm: Counter[UUID] = Counter()

    for one in prints:
        for model_id in models[one.attempt_id]:
            if one.end is PrintEnd.ENDED:
                # One that was confirmed with "Don't know yet" doesn't wait for a result any more.
                to_confirm[model_id] += not one.usage_confirmed
            else:
                # A print without a printer runs too; nobody knows how far it is.
                followed = active.get(one.attempt_id)
                running[model_id] = RunningPrint(
                    attempt_id=one.attempt_id,
                    name=one.name,
                    progress_pct=followed.progress_pct
                    if followed
                    else Reading[float](state=SignalState.UNKNOWN),
                )

    return {
        model_id: PrintFacts(running=running.get(model_id), to_confirm=to_confirm[model_id])
        for model_id in model_ids
    }


def _filament(session: Session, model_ids: Sequence[UUID]) -> dict[UUID, FilamentFacts]:
    needs = planner.model_needs(session, model_ids)
    check = planner.SpoolCheck(session, keeps_reservations=True)
    verdicts = check.verdicts(list(needs.values()), loaded_only=False)

    return {
        verdict.model_id: FilamentFacts(grams=_needed(needs[verdict.model_id]), on_hand=verdict)
        for verdict in verdicts
    }


def _needed(needs: ModelNeeds) -> NeededGrams:
    total = total_needed(needs)
    sources = [plate.source for plate in needs.needed_plates if plate.source is not None]

    return NeededGrams(
        known_g=total.known_g,
        is_complete=total.is_complete,
        unknown_plates=list(total.unknown_plates),
        pieces_not_counted=total.pieces_not_counted,
        waste_missing=any(plate.waste_missing for plate in needs.needed_plates),
        source=max(sources, key=_SOURCES.index, default=None),
    )


def _files(session: Session, model_ids: Sequence[UUID]) -> dict[UUID, FileFacts]:
    return {
        model_id: FileFacts(
            folder_offline_since=one.folder_offline_since, is_being_added=one.is_being_added
        )
        for model_id, one in imports.model_facts(session, model_ids).items()
    }

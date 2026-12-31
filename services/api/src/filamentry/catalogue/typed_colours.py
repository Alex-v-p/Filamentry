"""The material and colour that the owner typed with the grams of a plate.

The library knows what the slicer files say, what was set on a part and what was printed. Figures
typed by hand are only known to ``imports``, so they are added here, when the library has nothing.
"""

from collections.abc import Mapping, Sequence
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.core.signals import Provenance
from filamentry.imports import service as imports
from filamentry.imports.contracts import FigureSetView, PlateRequirement
from filamentry.library.contracts import Filament
from filamentry.library.schemas_browse import ModelSummary
from filamentry.planner import service as planner


def typed_filaments(session: Session, plates: Sequence[PlateRequirement]) -> list[Filament]:
    """Those of the typed figures in use, each once, in channel order.

    A channel that the owner left out, or with a known 0 g, isn't used and says nothing.
    """
    typed = [plate for plate in plates if plate.estimate_provenance is Provenance.MANUAL]

    if not typed:
        return []

    return _from_sets(typed, imports.figure_sets(session, [plate.plate_id for plate in typed]))


def _from_sets(
    typed: Sequence[PlateRequirement], sets: Mapping[UUID, Sequence[FigureSetView]]
) -> list[Filament]:
    found: dict[tuple[str, str], Filament] = {}

    for plate in typed:
        in_use = next(
            (
                one
                for one in sets.get(plate.plate_id, ())
                if one.summary.estimate_id == plate.estimate_id
            ),
            None,
        )

        # The whole library is read this way, so one odd plate may not take the list down.
        if in_use is None:
            continue

        for channel in in_use.channels:
            if channel.channel in in_use.not_used or channel.grams == 0:
                continue

            material = (channel.material or "").strip() or None
            colour = imports.colour_name(channel.colour_name, channel.colour_hex)

            if material or colour:
                key = ((material or "").casefold(), (colour or "").casefold())
                found.setdefault(key, Filament(material, colour, channel.colour_hex))

    return list(found.values())


def with_typed_filaments(session: Session, summaries: Sequence[ModelSummary]) -> list[ModelSummary]:
    """The same models, those without a known filament with what was typed for their plates."""
    unknown = [one.id for one in summaries if not one.filaments]

    if not unknown:
        return list(summaries)

    # Read for all of them at once: the plates that print the revisions in use.
    plate_ids = {
        model_id: [need.plate.plate_id for need in needs.plates if need.plate is not None]
        for model_id, needs in planner.model_needs(session, unknown).items()
    }
    plates = imports.plate_requirements(
        session, [plate_id for ids in plate_ids.values() for plate_id in ids]
    )
    typed = {
        plate_id: plate
        for plate_id, plate in plates.items()
        if plate.estimate_provenance is Provenance.MANUAL
    }

    if not typed:
        return list(summaries)

    sets = imports.figure_sets(session, list(typed))
    completed = []

    for summary in summaries:
        of_model = [typed[one] for one in plate_ids.get(summary.id, ()) if one in typed]
        filaments = _from_sets(of_model, sets)
        completed.append(
            summary.model_copy(update={"filaments": filaments}) if filaments else summary
        )

    return completed

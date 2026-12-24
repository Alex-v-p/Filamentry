"""Why the files of a model leave its need unknown, before any spool is looked at."""

from collections.abc import Callable, Sequence

from filamentry.imports.contracts import EstimateState
from filamentry.planner.contracts import CannotJudge, CannotJudgeCode, ModelNeeds, PlateNeed


def reason_in_file(needs: ModelNeeds) -> CannotJudge | None:
    if not needs.has_file:
        return CannotJudge(CannotJudgeCode.NO_FILE)

    # A part with too few pieces has figures, so it is no missing estimate.
    without_any_piece = needs.parts_without_plate - len(needs.short_parts)

    return reason_on_plates(needs.needed_plates, without_any_piece) or _too_few_pieces(needs)


def _too_few_pieces(needs: ModelNeeds) -> CannotJudge | None:
    """The last of the reasons in the files: the first part that is short."""
    if not needs.short_parts:
        return None

    part = needs.short_parts[0]

    return CannotJudge(
        CannotJudgeCode.TOO_FEW_PIECES,
        part_name=part.name,
        pieces_held=part.pieces_held,
        pieces_needed=part.pieces_needed,
    )


def reason_on_plates(
    plates: Sequence[PlateNeed], parts_without_plate: int = 0
) -> CannotJudge | None:
    """The first reason that applies, in the order of D1."""

    def lacks_grams(plate: PlateNeed) -> bool:
        return not plate.has_any_grams

    rules: tuple[tuple[CannotJudgeCode, Callable[[PlateNeed], bool]], ...] = (
        (CannotJudgeCode.NO_MATERIAL, lambda plate: _lacks(plate, "material")),
        (CannotJudgeCode.NO_COLOUR, lambda plate: _lacks(plate, "colour_name")),
        (
            CannotJudgeCode.OLD_ESTIMATE,
            lambda plate: plate.estimate_state is EstimateState.OLD,
        ),
        (
            CannotJudgeCode.NOT_CONFIRMED,
            lambda plate: plate.estimate_state is EstimateState.NOT_CONFIRMED,
        ),
        (CannotJudgeCode.NO_ESTIMATE, lacks_grams),
        (
            CannotJudgeCode.INCOMPLETE_ESTIMATE,
            lambda plate: any(filament.grams is None for filament in plate.filaments),
        ),
    )

    for code, applies in rules:
        found = [plate for plate in plates if applies(plate)]
        # A part that is on no plate has no figures either.
        without_plate = parts_without_plate if code is CannotJudgeCode.NO_ESTIMATE else 0

        if code is CannotJudgeCode.NO_ESTIMATE and not plates:
            without_plate = max(without_plate, 1)

        if found or without_plate:
            return CannotJudge(
                code,
                plate=found[0].plate if found else None,
                plates=len(found) + without_plate,
            )

    return None


def _lacks(plate: PlateNeed, name: str) -> bool:
    """A plate without any figures says that it has no estimate, and not what else is missing."""
    return plate.has_any_grams and any(getattr(one, name) is None for one in plate.filaments)

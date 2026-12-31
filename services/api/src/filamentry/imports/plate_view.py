"""Every set of figures of a plate, as the page of a model shows them.

Only a view: whether figures count is decided by the figures rule (``estimate_state.py``).
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.imports import figure_views
from filamentry.imports.contracts import (
    EstimateState,
    FigureSetView,
    FilamentChoice,
    PrintChoice,
)
from filamentry.imports.estimate_state import judge_plates

_PLACES = ("in_use", "beside", "history")


@dataclass(frozen=True)
class PlateFigures:
    # The set in the place of the estimate, whether it counts or not.
    shown: FigureSetView | None
    # All others that aren't history, the newest first.
    beside: tuple[FigureSetView, ...]

    # Pushed out by newer ones. Their file can still be the one to print.
    history: tuple[FigureSetView, ...] = ()

    @property
    def sets(self) -> tuple[FigureSetView, ...]:
        """Without the history."""
        return self.beside if self.shown is None else (self.shown, *self.beside)

    def for_filament(self, filaments: Sequence[FilamentChoice] | None) -> list[FigureSetView]:
        """The sets made for these filaments, the one in use first and the history last. None: the
        plate's own."""
        found = [one for one in (*self.sets, *self.history) if _is_for(one, filaments)]

        return sorted(found, key=lambda one: _PLACES.index(one.summary.place))


def files_of(figures: FigureSetView) -> tuple[UUID, ...]:
    first = figures.summary.model_file_id

    return figures.more_file_ids if first is None else (first, *figures.more_file_ids)


def is_current(figures: FigureSetView) -> bool:
    return figures.verdict.state is EstimateState.CURRENT


def _is_for(figures: FigureSetView, filaments: Sequence[FilamentChoice] | None) -> bool:
    made_for = figures.summary.for_filaments

    if made_for is None or filaments is None:
        return made_for is None and filaments is None

    return sorted(map(_key, made_for)) == sorted(map(_key, filaments))


def _key(filament: FilamentChoice) -> tuple[str, str]:
    return (filament.material or "").casefold(), (filament.colour_name or "").casefold()


def figures_of(
    session: Session,
    plate_ids: Sequence[UUID],
    choices: Mapping[UUID, PrintChoice] | None = None,
) -> dict[UUID, PlateFigures]:
    """``choices``: compares a plate with another revision, copies or filament for one print."""
    found = figure_views.figure_sets(session, plate_ids)
    # Figures for another filament are "in use" for that one. The plate shows those for its own.
    in_use = judge_plates(session, plate_ids)
    answers: dict[UUID, PlateFigures] = {}

    for plate_id in plate_ids:
        sets = found.get(plate_id, [])
        choice = (choices or {}).get(plate_id)

        if choice is not None:
            sets = _compared(session, plate_id, sets, choice)

        history = tuple(one for one in sets if one.summary.place == "history")
        sets = [one for one in sets if one.summary.place != "history"]
        shown_id = in_use[plate_id].estimate.id if plate_id in in_use else None
        shown = next((one for one in sets if one.summary.estimate_id == shown_id), None)

        # Which figures are in use belongs to the plate as it is. For another revision the ones
        # that were made for it can still be waiting beside those.
        if choice is not None and (shown is None or not is_current(shown)):
            made_for_it = (one for one in sets if is_current(one) and _is_for(one, None))
            shown = next(made_for_it, shown)

        answers[plate_id] = PlateFigures(
            shown, tuple(one for one in sets if one is not shown), history
        )

    return answers


def _compared(
    session: Session, plate_id: UUID, sets: Sequence[FigureSetView], choice: PrintChoice
) -> list[FigureSetView]:
    verdicts = {
        one.estimate_id: one.verdict for one in figure_views.compare_for(session, plate_id, choice)
    }

    return [
        replace(
            one,
            summary=replace(one.summary, state=verdicts[one.summary.estimate_id].state),
            verdict=verdicts[one.summary.estimate_id],
        )
        for one in sets
        if one.summary.estimate_id in verdicts
    ]

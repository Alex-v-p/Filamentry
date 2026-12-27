"""The state of a set of figures: worked out at every read, never stored."""

from dataclasses import dataclass, field, replace
from enum import StrEnum

from filamentry.imports.figures.by_date import ByDate, PlateHistory, judge_by_date
from filamentry.imports.figures.compare import Comparison, compare, pair_filaments
from filamentry.imports.figures.facts import (
    Confirmation,
    FigureSet,
    Origin,
    PlateFacts,
    PlateFilament,
    ShapeAnswer,
    with_filaments,
)
from filamentry.imports.figures.findings import Difference, ShapeReading
from filamentry.imports.figures.rows import SHAPE_ROWS, Row


class State(StrEnum):
    """In the order in which they are tried; the first that applies counts."""

    INCOMPLETE = "incomplete"
    OLD = "old"
    NOT_CONFIRMED = "not_confirmed"
    COULDNT_COMPARE = "couldnt_compare"
    CURRENT = "current"


def has_become_old(before: State, after: State) -> bool:
    """Figures that couldn't be compared count as old, and read so once they are stored."""
    counts_as_old = (State.OLD, State.COULDNT_COMPARE)

    return after in counts_as_old and before not in counts_as_old


class Reason(StrEnum):
    """Why, where the rows alone don't say it."""

    REVISION_BEFORE = "from_the_revision_before"
    SHAPE_NOT_CONFIRMED = "another_shape_was_sliced"  # "No" or "I don't know"
    PROJECT_QUESTION = "project_question_is_open"
    NO_SETTINGS = "neither_file_has_settings"
    SHAPE_NOT_READ = "shape_not_read"
    SIZE_UNKNOWN = "size_unknown"  # the unit of the STL is "I don't know" (E23)


@dataclass(frozen=True)
class PlateNow:
    """The plate now, with what else the rule needs to know about it."""

    facts: PlateFacts
    history: PlateHistory = field(default_factory=PlateHistory)
    # Another material is chosen on the plate than its project has.
    other_material: bool = False


@dataclass(frozen=True)
class Verdict:
    state: State
    # Whether the grams count, also when only the time is missing: a question about filament alone
    # ("Fits filament on hand", D1) needs no time.
    state_of_grams: State = State.INCOMPLETE
    # The same for the grams that are known, also when those of another colour are missing: a print
    # that runs or isn't confirmed holds them.
    state_of_known_grams: State = State.INCOMPLETE
    reason: Reason | None = None
    differences: tuple[Difference, ...] = ()
    # Listed values that are known on one side only.
    not_checked: tuple[Row, ...] = ()
    missing_in_both: tuple[Row, ...] = ()
    not_compared: tuple[Row, ...] = ()
    by_date: ByDate | None = None
    shape: ShapeReading = ShapeReading.READ
    # The mark "Shape not checked", which stays also after the confirmation.
    shape_not_checked: bool = False
    has_project: bool = True


def state_of(figures: FigureSet, plate: PlateNow, *, is_undecided: bool = False) -> Verdict:
    """``is_undecided``: "Which one is your project now?" is still open for their file, and the
    plate isn't the same in both files."""
    plate = _plate_with_their_filament(figures, plate)
    comparison = compare(
        plate.facts,
        figures.made_for,
        holds_shape=figures.holds_shape,
        other_material=plate.other_material,
        are_two_files=_is_another_file(figures, plate),
    )
    # What it would be without what is missing.
    if_complete = _judge(figures, plate, comparison, is_undecided)
    verdict = if_complete if figures.is_complete else Verdict(State.INCOMPLETE)
    state_of_grams = if_complete.state if figures.knows_grams else State.INCOMPLETE
    of_known_grams = if_complete.state if figures.knows_some_grams else State.INCOMPLETE

    reason = verdict.reason

    if (
        verdict.state is State.OLD
        and reason is None
        and _joined_another_revision(figures, plate.facts)
    ):
        reason = Reason.REVISION_BEFORE

    return replace(
        verdict,
        reason=reason,
        state_of_grams=state_of_grams,
        state_of_known_grams=of_known_grams,
        shape_not_checked=not figures.holds_shape,
        not_compared=comparison.not_compared,
        has_project=comparison.has_project,
    )


def _is_another_file(figures: FigureSet, plate: PlateNow) -> bool:
    """Whether the figures came from another file than the project of the plate."""
    project = plate.history.project

    if project is None or not figures.origin.is_slicer:
        return False

    return project.content is None or project.content != figures.made_for.content


def _plate_with_their_filament(figures: FigureSet, plate: PlateNow) -> PlateNow:
    """Figures for another filament are compared with the plate as if that filament is on it."""
    if figures.for_filaments is None:
        return plate

    chosen = with_filaments(plate.facts, figures.for_filaments)
    of_project = plate.history.project.materials if plate.history.project else None

    return replace(
        plate,
        facts=chosen,
        other_material=chosen.materials != (of_project or plate.facts.materials),
    )


def _judge(
    figures: FigureSet, plate: PlateNow, comparison: Comparison, is_undecided: bool
) -> Verdict:
    if is_undecided:
        return Verdict(State.COULDNT_COMPARE, reason=Reason.PROJECT_QUESTION)

    if comparison.differences:
        return Verdict(
            State.OLD,
            reason=_why_old(comparison.differences),
            differences=comparison.differences,
        )

    if _was_another_shape(figures, plate.facts):
        return Verdict(State.OLD, reason=Reason.SHAPE_NOT_CONFIRMED)

    if figures.holds_shape:
        if gone := _no_longer_known(figures, plate.facts):
            return Verdict(State.COULDNT_COMPARE, not_checked=gone)

        return _judge_with_shape(comparison)

    return _judge_without_shape(figures, plate, comparison)


def _why_old(differences: tuple[Difference, ...]) -> Reason | None:
    is_other_revision = any(one.row is Row.SHAPE and one.key == "revision" for one in differences)

    return Reason.REVISION_BEFORE if is_other_revision else None


def _was_another_shape(figures: FigureSet, now: PlateFacts) -> bool:
    answers = [figures.shape_answers.get(key) for key in shape_keys(now)]

    return ShapeAnswer.NO in answers or ShapeAnswer.UNKNOWN in answers


def shape_keys(plate: PlateFacts) -> list[str]:
    """What an answer about the shape is stored under: the shape, else the revision."""
    return [key for one in plate.objects or () if (key := one.shape or one.revision)]


def _no_longer_known(figures: FigureSet, now: PlateFacts) -> tuple[Row, ...]:
    """What the plate said when these figures were typed, and doesn't say any more.

    Without a project gaps don't count in general, but this one is between the plate then and now.
    """
    if figures.origin is not Origin.TYPED or now.has_project:
        return ()

    then = replace(figures.made_for, has_project=True)

    return tuple(compare(replace(now, has_project=True), then).missing_here)


def _judge_with_shape(comparison: Comparison) -> Verdict:
    reason = None

    if comparison.shape is ShapeReading.SIZE_UNKNOWN:
        reason = Reason.SIZE_UNKNOWN
    elif comparison.shape is not ShapeReading.READ:
        reason = Reason.SHAPE_NOT_READ
    elif comparison.has_no_settings and not comparison.is_same_content:
        reason = Reason.NO_SETTINGS

    not_checked = comparison.missing_on_one_side
    is_current = reason is None and not not_checked

    return Verdict(
        State.CURRENT if is_current else State.COULDNT_COMPARE,
        reason=reason,
        not_checked=not_checked,
        missing_in_both=comparison.missing_in_both,
        shape=comparison.shape,
    )


# --- Without a shape ------------------------------------------------------------------------------


def _judge_without_shape(figures: FigureSet, plate: PlateNow, comparison: Comparison) -> Verdict:
    now = plate.facts
    not_checked = tuple(
        sorted({*comparison.missing_on_one_side, *comparison.missing_in_both})
        if comparison.has_project
        else ()
    )

    is_confirmed = any(
        is_covered(now, figures, one, other_material=plate.other_material)
        for one in figures.confirmations
    )

    if is_confirmed:
        return Verdict(State.CURRENT, missing_in_both=comparison.missing_in_both)

    # After "No" or "I don't know" about one shape, another one asks for the confirmation again.
    last_confirmed = figures.confirmations[-1].number if figures.confirmations else 0
    is_asked_again = figures.refused_number > last_confirmed

    if figures.confirmations and not is_asked_again:
        since = _changed_since_confirming(now, figures, other_material=plate.other_material)

        if since:
            return Verdict(State.OLD, reason=_why_old(since), differences=since)

        return Verdict(
            State.NOT_CONFIRMED, not_checked=not_checked, missing_in_both=comparison.missing_in_both
        )

    if is_asked_again:
        by_date = None
    elif _joined_another_revision(figures, now):
        return Verdict(State.OLD, reason=Reason.REVISION_BEFORE)
    else:
        by_date = judge_by_date(figures, now, plate.history)

    if by_date is not None and by_date.outcome.is_old:
        return Verdict(State.OLD, differences=by_date.differences, by_date=by_date)

    return Verdict(
        State.NOT_CONFIRMED,
        not_checked=not_checked,
        missing_in_both=comparison.missing_in_both,
        by_date=by_date,
    )


def _joined_another_revision(figures: FigureSet, now: PlateFacts) -> bool:
    """A part has another revision in use than the one these figures came for (E9)."""
    of_part = dict(now.revisions)

    return any(
        part in of_part and of_part[part] != revision for part, revision in figures.joined_with
    )


def is_covered(
    now: PlateFacts, figures: FigureSet, confirmation: Confirmation, *, other_material: bool = False
) -> bool:
    """A confirmation holds whenever the plate is the same as then.

    It covers what was missing at that moment. A value that became known on one side, or went
    missing, isn't covered; one that is the same on both sides now needs no confirmation.
    """
    then = confirmation.plate

    if figures.for_filaments is not None:
        then = with_filaments(then, figures.for_filaments)

    # Also without a project a gap counts here: it is about the plate then and now.
    now = replace(now, has_project=True)
    then = replace(then, has_project=True)
    since = compare(now, then, other_material=other_material)

    if since.shape is not ShapeReading.READ:
        return False

    changed = {one.row for one in since.differences} | set(since.missing_on_one_side)
    with_file = compare(now, figures.made_for)
    not_settled_by_file = {*with_file.missing_on_one_side, *with_file.missing_in_both, *SHAPE_ROWS}

    if figures.made_for.objects:
        not_settled_by_file.discard(Row.COPIES)

    if changed & not_settled_by_file:
        return False

    # "Read it again" can find a value in the file that the plate doesn't know.
    only_in_file_then = set(compare(then, confirmation.file).missing_here)

    return set(with_file.missing_here) - SHAPE_ROWS <= only_in_file_then


def _changed_since_confirming(
    now: PlateFacts, figures: FigureSet, *, other_material: bool
) -> tuple[Difference, ...]:
    """The plate at the last confirmation fills in what the file doesn't say."""
    last = figures.confirmations[-1]

    then = filled_in(figures.made_for, last.plate)

    return compare(now, then, other_material=other_material).differences


def filled_in(file: PlateFacts, plate: PlateFacts) -> PlateFacts:
    """What the file says, and the plate for the rest."""
    return PlateFacts(
        objects=plate.objects or file.objects,
        filaments=_filaments_filled_in(file.filaments, plate.filaments),
        settings={**plate.settings, **file.settings},
        has_project=plate.has_project,
    )


def _filaments_filled_in(
    of_file: tuple[PlateFilament, ...] | None, of_plate: tuple[PlateFilament, ...] | None
) -> tuple[PlateFilament, ...] | None:
    if not of_file or not of_plate:
        return of_file or of_plate

    pairs, _, only_in_file = pair_filaments(of_plate, of_file)
    filled = [
        replace(
            other,
            material=other.material or one.material,
            colour=other.colour or one.colour,
            settings={**one.settings, **other.settings},
        )
        for one, other in pairs
    ]

    return (*filled, *only_in_file)

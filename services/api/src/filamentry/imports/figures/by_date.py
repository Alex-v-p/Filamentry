"""By date: what a slicing date says about figures without a shape that nobody ever confirmed.

The table with 11 rows in docs/design/D3.md, "By date". A row either makes the figures old or says
why it couldn't be checked, and then the owner's confirmation decides.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum

from filamentry.imports.figures.compare import compare
from filamentry.imports.figures.facts import (
    FigureSet,
    Moment,
    PlateFacts,
    ShapeAnswer,
    is_before,
    is_same_time,
)
from filamentry.imports.figures.findings import Difference
from filamentry.imports.figures.rows import Row


class DateOutcome(StrEnum):
    NOT_KNOWN = "date_not_known"  # nr. 1
    LATER_THAN_NOW = "date_later_than_now"  # nr. 1
    CHANGED_HERE_AFTER = "changed_here_after"  # nr. 2, old
    CHANGED_AFTER = "changed_after"  # nr. 3, old
    CHANGED_BETWEEN = "changed_between"  # nr. 4
    PROJECT_SAVED_AFTER = "project_saved_after"  # nr. 5
    PROJECT_WITHOUT_DATE = "project_without_date"  # nr. 6
    PROJECT_DOES_NOT_SAY = "project_does_not_say"  # nr. 6
    PROJECT_SAVED_THAT_DAY = "project_saved_that_day"  # nr. 7
    SHAPE_ADDED_AFTER = "shape_added_after"  # nr. 8
    SHAPE_ADDED_THAT_DAY = "shape_added_that_day"  # nr. 8
    CHANGED_HERE_THAT_DAY = "changed_here_that_day"  # nr. 9
    AFTER_LAST_SAVE = "after_last_save"  # nr. 10, nothing in the way
    NO_PROJECT = "no_project"  # nr. 11, nothing to say

    @property
    def is_old(self) -> bool:
        return self in (DateOutcome.CHANGED_HERE_AFTER, DateOutcome.CHANGED_AFTER)


@dataclass(frozen=True)
class ByDate:
    outcome: DateOutcome
    # The dates of the sentence: of a change, of a version, or of the two around the slicing.
    moments: tuple[Moment, ...] = ()
    differences: tuple[Difference, ...] = ()


@dataclass(frozen=True)
class Version:
    """A file that ever was the project of the plate, or a dated older one."""

    file: str
    facts: PlateFacts
    saved_at: Moment | None


@dataclass(frozen=True)
class ChangeHere:
    """A change of the plate that the owner made in the app."""

    at: Moment
    # The plate right before and right after it.
    before: PlateFacts
    after: PlateFacts
    # The revisions that this change took into use.
    revisions: frozenset[str] = frozenset()
    drop: str | None = None


@dataclass(frozen=True)
class ShapeSource:
    """The file that gave a revision the shape it has."""

    file: str | None
    added_at: Moment | None
    drop: str | None = None
    has_save_date: bool = False


@dataclass(frozen=True)
class PlateHistory:
    versions: tuple[Version, ...] = ()  # in the order in which they came
    changes: tuple[ChangeHere, ...] = ()  # oldest first
    shape_sources: Mapping[str, ShapeSource] | None = None  # per revision in use
    # The project here, without what was changed in the app.
    project: PlateFacts | None = None


def judge_by_date(figures: FigureSet, now: PlateFacts, history: PlateHistory) -> ByDate:
    """The first row that applies."""
    sliced = figures.sliced_at

    if figures.is_sliced_later_than_now:
        return ByDate(DateOutcome.LATER_THAN_NOW)

    if sliced is None:
        return ByDate(DateOutcome.NOT_KNOWN)

    versions = _versions_that_count(figures, history)

    return (
        _changed_here_after(figures, sliced, now, history)
        or _by_versions(figures, sliced, history.project or now, versions)
        or _shape_added(figures, sliced, now, history)
        or _changed_here_that_day(figures, sliced, now, history)
        or ByDate(
            DateOutcome.NO_PROJECT if history.project is None else DateOutcome.AFTER_LAST_SAVE
        )
    )


def _versions_that_count(figures: FigureSet, history: PlateHistory) -> list[Version]:
    if not figures.given_to:
        return list(history.versions)

    return [
        version
        for version in history.versions
        if figures.given_to & {revision for _, revision in version.facts.revisions}
    ]


def _unnamed(figures: FigureSet, differences: tuple[Difference, ...]) -> tuple[Difference, ...]:
    """Without the values that the sliced file names: those are compared with the plate itself."""
    return tuple(one for one in differences if not _names(figures.made_for, one))


def _names(file: PlateFacts, difference: Difference) -> bool:
    if difference.row in (Row.MATERIAL, Row.COLOUR):
        return bool(file.filaments)

    if difference.row is Row.COPIES:
        return bool(file.objects)

    if difference.key is None:
        return False

    return difference.key in file.settings or any(
        difference.key in one.settings for one in file.filaments or ()
    )


def _changes_that_count(figures: FigureSet, history: PlateHistory) -> list[ChangeHere]:
    """Taking a revision into use doesn't count for figures given to it, or from the same drop."""
    return [
        change
        for change in history.changes
        if not (
            change.revisions
            and (
                change.revisions <= figures.given_to
                or (change.drop is not None and change.drop == figures.drop)
            )
        )
    ]


def _changed_here_after(
    figures: FigureSet, sliced: Moment, now: PlateFacts, history: PlateHistory
) -> ByDate | None:
    """Nr. 2: still another value than at the slicing, because of a change here."""
    later = [
        change for change in _changes_that_count(figures, history) if is_before(sliced, change.at)
    ]

    return _still_changed(figures, now, later, DateOutcome.CHANGED_HERE_AFTER)


def _changed_here_that_day(
    figures: FigureSet, sliced: Moment, now: PlateFacts, history: PlateHistory
) -> ByDate | None:
    """Nr. 9: the slicing date holds only a day, so nobody knows which came first."""
    same_day = [
        change
        for change in _changes_that_count(figures, history)
        if is_same_time(sliced, change.at) and (sliced.is_only_day or change.at.is_only_day)
    ]

    return _still_changed(figures, now, same_day, DateOutcome.CHANGED_HERE_THAT_DAY)


def _still_changed(
    figures: FigureSet, now: PlateFacts, changes: list[ChangeHere], outcome: DateOutcome
) -> ByDate | None:
    if not changes:
        return None

    at_slicing = changes[0].before
    differences = _unnamed(figures, compare(now, at_slicing).differences)
    still_changed: dict[Row, Moment] = {}

    for change in changes:
        for one in compare(change.after, change.before).differences:
            still_changed[one.row] = change.at

    # A project that came later can differ as well; the versions have rows of their own.
    differences = tuple(one for one in differences if one.row in still_changed)

    if not differences:
        return None

    last = max((still_changed[one.row] for one in differences), key=_place_in_time)

    return ByDate(outcome, (last,), differences)


def _place_in_time(moment: Moment) -> tuple[int, float]:
    """For sorting only. A day without a time goes before the times of that day."""
    return moment.day.toordinal(), moment.at.timestamp() if moment.at else 0.0


def _saved_at(version: Version) -> tuple[int, float]:
    return _place_in_time(version.saved_at) if version.saved_at else (0, 0.0)


def _by_versions(
    figures: FigureSet, sliced: Moment, now: PlateFacts, versions: list[Version]
) -> ByDate | None:
    """Nr. 3 to 7. ``now`` is the project here, without what was changed in the app."""
    dated = sorted((one for one in versions if one.saved_at is not None), key=_saved_at)
    saved_after = [one for one in dated if one.saved_at and is_before(sliced, one.saved_at)]
    saved_before = [one for one in dated if one.saved_at and is_before(one.saved_at, sliced)]

    if saved_after:
        since = _changed_since(figures, now, saved_after[0], saved_before)

        if since is not None:
            return since

    if len(dated) < len(versions):
        return ByDate(DateOutcome.PROJECT_WITHOUT_DATE)

    if saved_after:
        return ByDate(DateOutcome.PROJECT_DOES_NOT_SAY)

    if len(saved_before) < len(dated):
        return ByDate(DateOutcome.PROJECT_SAVED_THAT_DAY)

    return None


def _changed_since(
    figures: FigureSet, now: PlateFacts, oldest_after: Version, saved_before: list[Version]
) -> ByDate | None:
    """Nr. 3 to 5. None: the version doesn't say a value, so nobody knows whether it changed."""
    since_then = compare(now, oldest_after.facts)
    changed_at = oldest_after.saved_at

    if changed_at is None:
        return None

    if differences := _unnamed(figures, since_then.differences):
        return ByDate(DateOutcome.CHANGED_AFTER, (changed_at,), differences)

    if saved_before:
        last_before = saved_before[-1]
        differences = _unnamed(figures, compare(now, last_before.facts).differences)

        if differences and last_before.saved_at is not None:
            moments = (last_before.saved_at, changed_at)

            return ByDate(DateOutcome.CHANGED_BETWEEN, moments, differences)

    if since_then.missing_on_one_side:
        return None

    return ByDate(DateOutcome.PROJECT_SAVED_AFTER, (changed_at,))


def _shape_added(
    figures: FigureSet, sliced: Moment, now: PlateFacts, history: PlateHistory
) -> ByDate | None:
    """Nr. 8: only for a shape from a file that doesn't say when it was saved, such as an STL."""
    for entry in now.objects or ():
        source = history.shape_sources.get(entry.revision or "") if history.shape_sources else None

        if source is None or source.has_save_date or source.added_at is None:
            continue

        came_together = source.drop is not None and source.drop == figures.drop
        said_yes = entry.shape and figures.shape_answers.get(entry.shape) is ShapeAnswer.YES

        if came_together or said_yes:
            continue

        if is_before(sliced, source.added_at):
            return ByDate(DateOutcome.SHAPE_ADDED_AFTER, (source.added_at,))

        if sliced.is_only_day and is_same_time(sliced, source.added_at):
            return ByDate(DateOutcome.SHAPE_ADDED_THAT_DAY, (source.added_at,))

    return None

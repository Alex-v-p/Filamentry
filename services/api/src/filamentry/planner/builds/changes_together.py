"""Changes that belong together, and changes that change nothing.

"Prints after" and the fit check are two fields about one link. Whoever changes one of them also
changes the other, so that the draft says the same whatever the order it is read in.
"""

from collections.abc import Iterable
from uuid import UUID

from filamentry.planner.builds.links import Links
from filamentry.planner.plan_contracts import DraftKind
from filamentry.planner.schemas_draft import AfterChange, DraftChange, FitCheckChange


def with_other_side(change: DraftChange, now: Links) -> list[DraftChange]:
    """``now``: the links with the draft as it was before this change."""
    if isinstance(change, AfterChange):
        return [change, *_without_checks(change, now)]

    if isinstance(change, FitCheckChange):
        return [change, *_with_order(change, now)]

    return [change]


def _without_checks(change: AfterChange, now: Links) -> Iterable[DraftChange]:
    for before in sorted(now.checks_before(change.plate_id) - set(change.after_plate_ids)):
        yield FitCheckChange(
            kind=DraftKind.FIT_CHECK,
            project_id=change.project_id,
            plate_id=before,
            waiting_plate_ids=_sorted(now.waiting_for(before) - {change.plate_id}),
        )


def _with_order(change: FitCheckChange, now: Links) -> Iterable[DraftChange]:
    for waiting in sorted(set(change.waiting_plate_ids)):
        after = now.after(waiting)

        if change.plate_id not in after:
            yield AfterChange(
                kind=DraftKind.AFTER,
                project_id=change.project_id,
                plate_id=waiting,
                after_plate_ids=_sorted(after | {change.plate_id}),
            )


def _sorted(plate_ids: Iterable[UUID]) -> list[UUID]:
    return sorted(plate_ids)

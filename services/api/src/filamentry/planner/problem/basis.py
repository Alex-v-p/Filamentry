"""Everything a plan rests on, to see at Accept whether it still holds."""

import json
from collections.abc import Mapping
from hashlib import sha256
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.planner.plan_contracts import ChangedInput, PlanBasis, StoredPlan
from filamentry.planner.problem.build import PlanQuestion, ask, planner_now
from filamentry.planner.stored_dates import stored_date
from filamentry.spools.contracts import SlotState

_DRAFT = "draft"
_SETTINGS = "settings"
_ACCEPTED = "accepted_plan"
_PROJECTS = "projects"
_SPOOLS = "spools"
_SLOTS = "slots"
_FIGURES = "figures"
_PRINTS = "prints"

_CHANGED = {
    _DRAFT: ChangedInput.DRAFT,
    _SPOOLS: ChangedInput.WEIGHT,
    _SLOTS: ChangedInput.SLOT,
    _FIGURES: ChangedInput.ESTIMATE,
    _SETTINGS: ChangedInput.RULES,
    _PROJECTS: ChangedInput.PROJECT,
    _PRINTS: ChangedInput.PRINT,
}


def basis_now(session: Session) -> PlanBasis:
    """The version of the draft, the settings and the accepted plan; projects, slots, figures and
    prints with their state; and the stock number of every spool that was looked at, unused ones
    too, because ``spools.replace_reservations`` only checks the spools it is given."""
    return basis_of(ask(session, planner_now(session)))


def basis_of(question: PlanQuestion) -> PlanBasis:
    """What this question was made from. The changes of a rules or draft preview don't belong in it.
    An answer about a fit that isn't saved would: it moves prints and figures. So a fit preview
    takes the basis of the same question without that answer.
    """
    book = question.book
    parts: dict[str, Any] = {
        _DRAFT: question.draft_version,
        _SETTINGS: {
            "version": question.settings_version,
            "dates": [stored_date(one) for one in question.dates],
        },
        _ACCEPTED: None if question.accepted is None else str(question.accepted.plan_id),
        _PROJECTS: {
            str(one.project_id): {
                "version": one.version,
                "prints": sorted(
                    f"{run.run_id}:{run.stage}:{run.is_left_out}:{run.waits_for_slice}"
                    for run in book.runs.values()
                    if run.project_id == one.project_id and run.is_open
                ),
                "fit_checks": sorted(
                    f"{check.test_run_id}>{run_id}"
                    for check in book.fit_checks
                    for run_id in check.waiting_run_ids
                    if book.runs[check.test_run_id].project_id == one.project_id
                ),
            }
            for one in book.projects.values()
        },
        _SPOOLS: {str(spool_id): one.revision for spool_id, one in question.stock.items()},
        _SLOTS: [_slot(place) for place in (*question.slots.slots, question.slots.holder)],
        _FIGURES: {
            str(run_id): [
                _text(one.estimate_id),
                one.state,
                _text(plate.estimate_id)
                if (plate := book.plates.get(book.runs[run_id].plate_id)) is not None
                else None,
            ]
            for run_id, one in question.figures.items()
        },
        _PRINTS: _prints(question),
    }

    # As it comes back from the database, so that a stored one compares equal.
    parts = json.loads(json.dumps(parts, sort_keys=True))

    return PlanBasis(_fingerprint(parts), parts)


def _slot(place: SlotState) -> list[str | int | None]:
    return [
        place.slot_kind,
        place.channel,
        place.content,
        None if place.spool_id is None else str(place.spool_id),
    ]


def _prints(question: PlanQuestion) -> dict[str, Any]:
    """Without the moment a running print ends: that is a forecast, which moves all the time."""
    known: dict[str, Any] = {
        str(one.attempt_id): {"runs": True, "planned_run": _text(one.planned_run_id)}
        for one in question.bed.running
    }

    for run in question.book.started_runs:
        if run.attempt is not None:
            known[str(run.attempt.attempt_id)] = {
                "planned_run": str(run.run_id),
                "stage": run.stage,
                "state": run.attempt.state,
                "is_confirmed": run.attempt.usage_confirmed,
                "pieces": [
                    [str(one.revision_id), one.copies, one.good, one.failed]
                    for one in run.attempt.contents
                ],
            }

    for running in question.bed.running:
        known[str(running.attempt_id)]["end_unknown"] = running.ends_at is None

    return known


def _text(value: UUID | None) -> str | None:
    return None if value is None else str(value)


def _fingerprint(parts: Mapping[str, Any]) -> str:
    return sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()


def changed_since(session: Session, plan: StoredPlan) -> tuple[ChangedInput, ...]:
    """Empty: the proposal can still be accepted. The draft goes first."""
    now = planner_now(session)

    return changed_between(plan.basis, basis_of(ask(session, now))) + (
        (ChangedInput.FIRST_START_PASSED,)
        if any(
            run.starts_at is not None and run.starts_at < now and not run.had_started
            for run in plan.runs
        )
        else ()
    )


def changed_between(before: PlanBasis, now: PlanBasis) -> tuple[ChangedInput, ...]:
    """Another accepted plan has no name of its own here: whoever accepts looks at that first."""
    return tuple(
        changed
        for name, changed in _CHANGED.items()
        if before.parts.get(name) != now.parts.get(name)
    )

"""Writing and reading whole plans: the one place that knows how a plan is kept in its tables.

``calculating`` stores proposals, ``accepting`` makes one of them the accepted plan, and the loader
of the sample plan does both. None of this touches filament: a stored plan holds nothing until its
reservations are made, by the caller and in the same transaction.
"""

from collections import defaultdict
from dataclasses import asdict, fields
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from filamentry.core.errors import ConflictError
from filamentry.core.quantities import format_decimal
from filamentry.imports.contracts import EstimateState
from filamentry.planner.contracts import PlannerValues
from filamentry.planner.plan_contracts import (
    Cause,
    CauseCode,
    LeftOut,
    LeftOutBy,
    NewPlan,
    NightSwitches,
    PlanBasis,
    PlanLeftOutReason,
    PlanLine,
    PlanMadeWith,
    PlanRefusal,
    PlanRun,
    PlanState,
    PlanTotals,
    StoredPlan,
)
from filamentry.planner.plan_models import PlanLineRow, PlanRow, PlanRunRow
from filamentry.planner.preferences import read_value, stored_value

_TOTALS = tuple(one.name for one in fields(PlanTotals))
_LINE = tuple(one.name for one in fields(PlanLine))
# Columns of a planned print with the same name and value as in ``PlanRun``.
_RUN = tuple(
    one.name for one in fields(PlanRun) if one.name not in ("estimate_state", "left_out", "lines")
)


def lock_planner(session: Session) -> None:
    """The planner's own lock, until the transaction ends: whoever changes a plan holds it.

    It goes before every other lock: project rows, prints, planned prints, slots, spools. Code that
    holds a print or a spool never asks for it.
    """
    session.execute(select(func.pg_advisory_xact_lock(func.hashtextextended("planner", 0))))


# --- Writing --------------------------------------------------------------------------------------


def store_proposal(session: Session, plan: NewPlan, at: datetime) -> UUID:
    """Stores the open proposal, in the place of the one there is. Requires ``lock_planner``."""
    _replace_proposal(session, at)
    accepted = _row_in(session, PlanState.ACCEPTED)

    row = PlanRow(
        state=PlanState.PROPOSAL,
        is_demo=plan.is_demo,
        previous_plan_id=None if accepted is None else accepted.id,
        calculation_id=plan.calculation_id,
        causes=[{"code": one.code, "facts": one.facts} for one in plan.causes],
        about_project_id=plan.about_project_id,
        about_plate_id=plan.about_plate_id,
        first_project_id=plan.first_project_id,
        is_proven=plan.is_proven,
        basis_fingerprint=plan.basis.fingerprint,
        basis=plan.basis.parts,
        settings_version=plan.made_with.settings_version,
        settings={
            one.name: stored_value(getattr(plan.made_with.settings, one.name))
            for one in fields(PlannerValues)
        },
        draft_version=plan.draft_version,
        draft=plan.draft,
        night_switches=_stored_switches(plan.night_switches),
        created_at=at,
        **{name: getattr(plan.totals, name) for name in _TOTALS},
    )
    session.add(row)
    session.flush()

    for run in plan.runs:
        _add_run(session, row.id, run)

    session.flush()

    return row.id


def mark_accepted(session: Session, plan_id: UUID, at: datetime) -> int:
    """Makes the open proposal the accepted plan, and returns its number. The plan before it
    becomes an earlier version.

    Only this record: the caller has checked the proposal and makes the reservations. Requires
    ``lock_planner``.
    """
    row = session.get(PlanRow, plan_id, populate_existing=True)

    if row is None or row.state != PlanState.PROPOSAL:
        raise ConflictError("This plan was replaced by another one.", code=PlanRefusal.NOT_OPEN)

    before = _row_in(session, PlanState.ACCEPTED)

    if before is not None:
        before.state = PlanState.REPLACED
        before.closed_at = at
        # Only one plan is accepted, so the old one goes first.
        session.flush()

    row.number = (session.scalar(select(func.max(PlanRow.number))) or 0) + 1
    row.state = PlanState.ACCEPTED
    row.accepted_at = at
    session.flush()

    return row.number


def _replace_proposal(session: Session, at: datetime) -> None:
    """Its address stays, to lead to the newest one. What it planned isn't kept."""
    row = _row_in(session, PlanState.PROPOSAL)

    if row is None:
        return

    row.state = PlanState.REPLACED
    row.closed_at = at
    session.execute(delete(PlanRunRow).where(PlanRunRow.plan_id == row.id))
    session.flush()


def _add_run(session: Session, plan_id: UUID, run: PlanRun) -> None:
    left_out = run.left_out
    row = PlanRunRow(
        plan_id=plan_id,
        estimate_state=run.estimate_state,
        left_out_by=None if left_out is None else left_out.by,
        left_out_reason=None if left_out is None else left_out.reason,
        left_out_facts=None if left_out is None else _stored_facts(left_out),
        **{name: getattr(run, name) for name in _RUN},
    )
    session.add(row)
    session.flush()
    session.add_all(PlanLineRow(plan_run_id=row.id, **asdict(line)) for line in run.lines)


def _stored_facts(left_out: LeftOut) -> dict[str, Any]:
    return {
        "channel": left_out.channel,
        "spool_id": None if left_out.spool_id is None else str(left_out.spool_id),
        "needed_g": None if left_out.needed_g is None else format_decimal(left_out.needed_g),
        "short_g": None if left_out.short_g is None else format_decimal(left_out.short_g),
        "at_least": left_out.at_least,
        "waits_for_run_id": (
            None if left_out.waits_for_run_id is None else str(left_out.waits_for_run_id)
        ),
    }


def _stored_switches(switches: NightSwitches | None) -> dict[str, Any] | None:
    if switches is None:
        return None

    return {
        **asdict(switches),
        "exception_plate_ids": [str(one) for one in switches.exception_plate_ids],
    }


# --- Reading --------------------------------------------------------------------------------------


def accepted_plan(session: Session) -> StoredPlan | None:
    row = _row_in(session, PlanState.ACCEPTED)

    return None if row is None else _read(session, row)


def open_proposal(session: Session) -> StoredPlan | None:
    row = _row_in(session, PlanState.PROPOSAL)

    return None if row is None else _read(session, row)


def read_plan(session: Session, plan_id: UUID) -> StoredPlan | None:
    """In any state. A proposal that was replaced has no runs any more."""
    row = session.get(PlanRow, plan_id, populate_existing=True)

    return None if row is None else _read(session, row)


def _row_in(session: Session, state: PlanState) -> PlanRow | None:
    return session.scalars(
        select(PlanRow).where(PlanRow.state == state).execution_options(populate_existing=True)
    ).one_or_none()


def _read(session: Session, row: PlanRow) -> StoredPlan:
    return StoredPlan(
        plan_id=row.id,
        state=PlanState(row.state),
        number=row.number,
        previous_plan_id=row.previous_plan_id,
        made_at=row.created_at,
        accepted_at=row.accepted_at,
        closed_at=row.closed_at,
        causes=tuple(Cause(CauseCode(one["code"]), one["facts"]) for one in row.causes),
        basis=PlanBasis(row.basis_fingerprint, row.basis),
        made_with=PlanMadeWith(
            row.settings_version,
            PlannerValues(**{name: read_value(name, one) for name, one in row.settings.items()}),
        ),
        totals=PlanTotals(**{name: getattr(row, name) for name in _TOTALS}),
        runs=_read_runs(session, row.id),
        is_proven=row.is_proven,
        is_demo=row.is_demo,
        draft_version=row.draft_version,
        draft=row.draft,
        about_project_id=row.about_project_id,
        about_plate_id=row.about_plate_id,
        first_project_id=row.first_project_id,
        night_switches=_read_switches(row.night_switches),
        calculation_id=row.calculation_id,
    )


def _read_runs(session: Session, plan_id: UUID) -> tuple[PlanRun, ...]:
    """In the order of the plan, and what is left out after it."""
    rows = session.scalars(
        select(PlanRunRow)
        .where(PlanRunRow.plan_id == plan_id)
        .order_by(PlanRunRow.place.asc().nulls_last(), PlanRunRow.id)
    ).all()
    lines: defaultdict[UUID, list[PlanLine]] = defaultdict(list)
    found = session.scalars(
        select(PlanLineRow)
        .where(PlanLineRow.plan_run_id.in_([row.id for row in rows]))
        .order_by(PlanLineRow.channel)
    )

    for line in found:
        lines[line.plan_run_id].append(PlanLine(**{name: getattr(line, name) for name in _LINE}))

    return tuple(
        PlanRun(
            estimate_state=None
            if row.estimate_state is None
            else EstimateState(row.estimate_state),
            left_out=_read_left_out(row),
            lines=tuple(lines[row.id]),
            **{name: getattr(row, name) for name in _RUN},
        )
        for row in rows
    )


def _read_left_out(row: PlanRunRow) -> LeftOut | None:
    if row.left_out_by is None:
        return None

    facts = row.left_out_facts or {}

    return LeftOut(
        by=LeftOutBy(row.left_out_by),
        reason=None if row.left_out_reason is None else PlanLeftOutReason(row.left_out_reason),
        channel=facts.get("channel"),
        spool_id=_uuid(facts.get("spool_id")),
        needed_g=_grams(facts.get("needed_g")),
        short_g=_grams(facts.get("short_g")),
        at_least=facts.get("at_least", False),
        waits_for_run_id=_uuid(facts.get("waits_for_run_id")),
    )


def _read_switches(stored: dict[str, Any] | None) -> NightSwitches | None:
    if stored is None:
        return None

    exceptions = tuple(UUID(one) for one in stored["exception_plate_ids"])

    return NightSwitches(**{**stored, "exception_plate_ids": exceptions})


def _uuid(stored: str | None) -> UUID | None:
    return None if stored is None else UUID(stored)


def _grams(stored: str | None) -> Decimal | None:
    return None if stored is None else Decimal(stored)

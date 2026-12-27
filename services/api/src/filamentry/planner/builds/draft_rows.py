"""The rows of the one draft: reading, writing and its version. What a change means is elsewhere."""

from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from pydantic import TypeAdapter
from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.core.clock import utc_now
from filamentry.planner.builds.stored import OPEN
from filamentry.planner.models import ProjectRow, RunRow
from filamentry.planner.plan_contracts import DraftKind, draft_field
from filamentry.planner.plan_models import DRAFT_ID, DraftChangeRow, DraftRow, PlanRunRow
from filamentry.planner.schemas_draft import (
    ApprovalChange,
    CopiesChange,
    DraftChange,
    LeftOutChange,
    PartsChange,
    PinChange,
    SpoolChange,
    field_of,
)

READ: TypeAdapter[DraftChange] = TypeAdapter(DraftChange)

type RunChange = PinChange | SpoolChange | ApprovalChange | LeftOutChange


@dataclass(frozen=True)
class StoredChange:
    field: str
    change: DraftChange
    project_id: UUID | None
    changed_at: datetime
    is_used: bool  # false: its project isn't open


def version_of(session: Session) -> int:
    """0: nothing was ever changed."""
    row = session.get(DraftRow, DRAFT_ID, populate_existing=True)

    return 0 if row is None else row.version


def bump(session: Session) -> int:
    """Every change raises the version. Requires ``lock_planner``, which keeps two apart."""
    row = session.get(DraftRow, DRAFT_ID, with_for_update=True, populate_existing=True)

    if row is None:
        row = DraftRow(id=DRAFT_ID)
        session.add(row)
    else:
        row.updated_at = utc_now()

    session.flush()

    return row.version


def read_all(session: Session) -> list[StoredChange]:
    """The oldest change first."""
    rows = session.execute(
        select(DraftChangeRow, ProjectRow.state)
        .outerjoin(ProjectRow, ProjectRow.id == DraftChangeRow.project_id)
        .order_by(DraftChangeRow.changed_at, DraftChangeRow.field)
        .execution_options(populate_existing=True)
    ).all()

    return [
        StoredChange(
            field=row.field,
            change=READ.validate_python(row.value),
            project_id=row.project_id,
            changed_at=row.changed_at,
            is_used=row.project_id is None or state == OPEN,
        )
        for row, state in rows
    ]


def write(session: Session, changes: Iterable[DraftChange]) -> None:
    now = utc_now()

    for change in changes:
        name = field_of(change)
        row = session.get(DraftChangeRow, name, populate_existing=True)
        value = change.model_dump(mode="json")

        if row is None:
            session.add(
                DraftChangeRow(
                    field=name,
                    kind=change.kind,
                    project_id=project_of(session, change),
                    value=value,
                    changed_at=now,
                )
            )
        else:
            row.value = value
            row.changed_at = now

    session.flush()


def remove(session: Session, names: Collection[str]) -> None:
    for name in names:
        row = session.get(DraftChangeRow, name)

        if row is not None:
            session.delete(row)

    session.flush()


def project_of(session: Session, change: DraftChange) -> UUID | None:
    if isinstance(change, PinChange | SpoolChange | ApprovalChange | LeftOutChange):
        return project_of_run(session, change.run_id)

    return change.project_id


def project_of_run(session: Session, run_id: UUID) -> UUID | None:
    """Also of a second try that only stands in a plan yet."""
    row = session.get(RunRow, run_id)

    if row is not None:
        return row.project_id

    return session.scalar(select(PlanRunRow.project_id).where(PlanRunRow.run_id == run_id).limit(1))


# --- More copies outside the draft ----------------------------------------------------------------


def raise_copies(session: Session, project_id: UUID, plate_id: UUID, more: int) -> None:
    """ "Add models" adds copies to the project itself, so a total in the draft goes up as much."""
    name = draft_field(DraftKind.COPIES, project_id, plate_id)
    row = session.get(DraftChangeRow, name, populate_existing=True)

    if row is None:
        return

    change = CopiesChange.model_validate(row.value)
    write(session, [change.model_copy(update={"copies": min(change.copies + more, 99)})])
    bump(session)


def raise_sets(session: Session, project_id: UUID, more: int) -> None:
    name = draft_field(DraftKind.PARTS, project_id)
    row = session.get(DraftChangeRow, name, populate_existing=True)

    if row is None:
        return

    change = PartsChange.model_validate(row.value)
    write(session, [change.model_copy(update={"sets": min(change.sets + more, 99)})])
    bump(session)

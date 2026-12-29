"""What projects were before a draft was stored in them, and putting that back.

Only the difference is kept, in JSON: which rows were added, removed or changed. Putting it back
leaves alone what changed again since, because per value the later change counts.
"""

from collections.abc import Collection, Mapping
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from filamentry.core.database import Base, UtcDateTime
from filamentry.planner.models import ProjectPartRow, ProjectPlateRow, ProjectRow, RunRow
from filamentry.planner.plan_models import ApprovalRow, PlateLinkRow
from filamentry.printer import service as printer

type Values = dict[str, Any]
type Snapshot = dict[str, dict[str, Values]]  # by table and ID

# In the order in which rows can be added: a row comes after what it refers to.
_TABLES: dict[str, type[Any]] = {
    "projects": ProjectRow,
    "parts": ProjectPartRow,
    "plates": ProjectPlateRow,
    "links": PlateLinkRow,
    "runs": RunRow,
    "approvals": ApprovalRow,
}
# The project itself is never added or removed here, and its state isn't part of a draft.
_OF_PROJECT = ("sets", "deadline_at", "when_late")


def take(session: Session, project_ids: Collection[UUID]) -> Snapshot:
    session.flush()

    return {
        table: {
            str(row.id): row_values(row)
            for row in session.scalars(
                _rows_of(table, project_ids).execution_options(populate_existing=True)
            )
        }
        for table in _TABLES
    }


def _rows_of(table: str, project_ids: Collection[UUID]) -> Select[Any]:
    row = _TABLES[table]
    plates = select(ProjectPlateRow.id).where(ProjectPlateRow.project_id.in_(project_ids))
    runs = select(RunRow.id).where(RunRow.project_id.in_(project_ids))

    match table:
        case "projects":
            return select(row).where(ProjectRow.id.in_(project_ids))
        case "links":
            return select(row).where(PlateLinkRow.after_id.in_(plates))
        case "approvals":
            return select(row).where(ApprovalRow.run_id.in_(runs))
        case "runs":
            # A first try before its second one, which refers to it.
            return select(row).where(row.project_id.in_(project_ids)).order_by(RunRow.try_number)
        case _:
            return select(row).where(row.project_id.in_(project_ids))


def row_values(row: Any) -> Values:
    names = _OF_PROJECT if isinstance(row, ProjectRow) else row.__table__.columns.keys()

    return {name: _to_json(getattr(row, name)) for name in names}


def _to_json(value: Any) -> Any:
    if isinstance(value, (UUID, Decimal)):
        return str(value)

    return value.isoformat() if isinstance(value, datetime) else value


def difference(before: Snapshot, after: Snapshot) -> dict[str, Any]:
    """Empty when nothing differs."""
    found: dict[str, Any] = {}

    for table in _TABLES:
        old, new = before[table], after[table]
        one = {
            "added": [key for key in new if key not in old],
            "removed": [old[key] for key in old if key not in new],
            "changed": {
                key: changed
                for key in old.keys() & new.keys()
                if (
                    changed := {
                        name: [old[key][name], new[key][name]]
                        for name in old[key]
                        if old[key][name] != new[key][name]
                    }
                )
            },
        }

        if any(one.values()):
            found[table] = one

    return found


def put_back(session: Session, kept: Mapping[str, Any]) -> None:
    """The caller makes sure that no print of what was added has started; one that did stays."""
    for table in reversed(_TABLES):
        _remove_added(session, table, kept.get(table, {}).get("added", []))

    for table, row in _TABLES.items():
        of_table = kept.get(table, {})

        for values in of_table.get("removed", []):
            if session.get(row, UUID(values["id"])) is None:
                session.add(row(**{name: _load(row, name, one) for name, one in values.items()}))
                session.flush()

        for key, changed in of_table.get("changed", {}).items():
            stored = session.get(row, UUID(key), populate_existing=True)

            if stored is not None:
                _restore(stored, changed)

        session.flush()


def _remove_added(session: Session, table: str, keys: list[str]) -> None:
    ids = [UUID(key) for key in keys]

    if table == "runs":
        started = {one.planned_run_id for one in printer.attempts_for_runs(session, ids)}
        ids = [one for one in ids if one not in started]

    for one in ids:
        stored = session.get(_TABLES[table], one)

        if stored is not None:
            session.delete(stored)

    session.flush()


def _restore(stored: Any, changed: Mapping[str, list[Any]]) -> None:
    for name, (old, new) in changed.items():
        now = _to_json(getattr(stored, name))

        # Copies and sets that "Add models" added since stay added.
        if name in ("copies", "sets"):
            setattr(stored, name, max(now - new + old, 1))
        elif now == new:
            setattr(stored, name, _load(type(stored), name, old))


def _load(row: type[Any], name: str, value: Any) -> Any:
    if value is None:
        return None

    column_type = row.__table__.columns[name].type

    # It has no ``python_type`` of its own.
    if isinstance(column_type, UtcDateTime):
        return datetime.fromisoformat(value)

    if column_type.python_type is Decimal:
        return Decimal(value)
    return UUID(value) if column_type.python_type is UUID else value


def from_values[Row: Base](row: type[Row], values: Values) -> Row:
    return row(**{name: _load(row, name, one) for name, one in values.items()})

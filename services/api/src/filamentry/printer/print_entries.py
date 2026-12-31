"""Read earlier breakdowns. New prints keep each allocation in the ledger itself."""

from collections.abc import Mapping, Sequence
from decimal import Decimal
from typing import Any

from filamentry.spools.contracts import UsageLine

type Row = dict[str, Any]
type Place = tuple[str | None, int | None]
type Entries = dict[Place, list[Row]]


def entered(values: Mapping[str, Any]) -> UsageLine:
    return UsageLine(**values)


def _place(row: Mapping[str, Any]) -> Place:
    return row["spool_id"], row["channel"]


def _total(entries: Sequence[Row]) -> Decimal | None:
    if any(entry["grams"] is None for entry in entries):
        return None

    return sum((Decimal(entry["grams"]) for entry in entries), Decimal(0))


def attach(rows: list[Row], details: Entries) -> list[Row]:
    """A breakdown can only describe the exact amount returned by the ledger."""
    result = []
    for row in rows:
        entries = details.get(_place(row))
        amount = Decimal(row["grams"]) if row["grams"] is not None else None
        if entries and not row.get("line_id") and _total(entries) == amount:
            result.append({**row, "entries": entries})
        else:
            result.append(row)

    return result


def retain(previous: list[Row], rows: list[Row]) -> list[Row]:
    details = {_place(row): row["entries"] for row in previous if row.get("entries")}
    return attach(rows, details) if details else rows


def editable(rows: Sequence[Mapping[str, Any]]) -> list[Row]:
    """Expand only for the owner and the patch editor. Accounting keeps the original row."""
    return [{**row, **entry} for row in rows for entry in row.get("entries") or [{}]]

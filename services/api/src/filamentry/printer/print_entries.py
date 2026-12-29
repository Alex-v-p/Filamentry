"""Preserve the owner's entries within one unallocated usage line.

Only the ledger supplies the booked rows. A breakdown on the print is editable evidence,
never a second source of stock movements. No slot or spool is invented for a missing one.
"""

from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from decimal import Decimal
from typing import Any
from uuid import UUID

from filamentry.core.errors import InvalidInputError
from filamentry.core.quantities import format_decimal
from filamentry.core.signals import Provenance
from filamentry.spools.contracts import UsageLine

type Row = dict[str, Any]
type Place = tuple[str | None, int | None]
type Entries = dict[Place, list[Row]]

_NATIVE_IDS = "line_id" in UsageLine.__dataclass_fields__


@dataclass(frozen=True)
class _Entry(UsageLine):
    line_id: UUID | None = None


def entered(values: Mapping[str, Any]) -> UsageLine:
    if _NATIVE_IDS:
        return UsageLine(**values)
    if values.get("line_id") is not None:
        return _Entry(**values)

    return UsageLine(**{key: value for key, value in values.items() if key != "line_id"})


def _place(row: Mapping[str, Any]) -> Place:
    return row["spool_id"], row["channel"]


def _total(entries: Sequence[Row]) -> Decimal | None:
    if any(entry["grams"] is None for entry in entries):
        return None

    return sum((Decimal(entry["grams"]) for entry in entries), Decimal(0))


def for_save(lines: tuple[UsageLine, ...]) -> tuple[tuple[UsageLine, ...], Entries]:
    """The existing accounting key is (spool, channel). Only manual unknowns can share it."""
    if _NATIVE_IDS or not any(isinstance(line, _Entry) for line in lines):
        return lines, {}

    rows: dict[Place, list[UsageLine]] = {}
    for line in lines:
        place = (str(line.spool_id) if line.spool_id else None, line.channel)
        rows.setdefault(place, []).append(line)

    usage = []
    details: Entries = {}
    for place, group in rows.items():
        first = group[0]
        if len(group) > 1 and any(
            line.spool_id is not None
            or line.provenance is not Provenance.MANUAL
            or line.after_weigh_in_g is not None
            or line.part_after_unknown
            or not isinstance(line, _Entry)
            for line in group
        ):
            raise InvalidInputError("Choose a different spool or channel.", code="duplicate_line")

        if isinstance(first, _Entry):
            details[place] = [
                {
                    "line_id": str(line.line_id),
                    "grams": None if line.grams is None else format_decimal(line.grams),
                }
                for line in group
                if isinstance(line, _Entry)
            ]
            if len(group) > 1:
                first = replace(first, grams=_total(details[place]))

            values = asdict(first)
            del values["line_id"]
            first = UsageLine(**values)

        usage.append(first)

    return tuple(usage), details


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

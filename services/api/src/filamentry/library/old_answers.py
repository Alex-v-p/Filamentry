"""What the list answered before it had ``standing``, ``reasons`` and ``choices``.

Only tests of other modules still read this: test_wave1_flow.py, test_printer_fixes_contents.py and
test_ai_fakes.py (``LibraryQuery.fit``). Delete this file and its uses once they read the new
answers; nothing new may use it.
"""

from collections.abc import Sequence
from dataclasses import replace
from typing import TYPE_CHECKING, Any
from uuid import UUID

from pydantic import BaseModel, Field

from filamentry.library.contracts import (
    FilterChoices,
    FitResult,
    LibraryQuery,
    PrintOutcome,
    Reason,
    ResultChoice,
)

if TYPE_CHECKING:
    # These build on the schemas that use this file.
    from filamentry.library.outcomes import ModelPrint
    from filamentry.library.standings import PartStanding

_RESULTS = {
    PrintOutcome.SUCCESS: ResultChoice.GOOD,
    PrintOutcome.FAILED: ResultChoice.FAILED,
    PrintOutcome.CANCELLED: ResultChoice.CANCELLED,
    PrintOutcome.UNKNOWN: ResultChoice.UNKNOWN,
}


class OldRevision(BaseModel):
    part_id: UUID
    part_name: str | None
    revision_id: UUID
    revision_label: str
    fit: FitResult


class OldSummary(BaseModel):
    print_count: int = Field(deprecated=True)
    prints_with_unknown_contents: int = Field(deprecated=True)
    matched: dict[str, str] = Field(deprecated=True)
    best_revisions: list[OldRevision] = Field(deprecated=True)


def old_summary(
    parts: Sequence[PartStanding], prints: Sequence[ModelPrint], reasons: Sequence[Reason]
) -> dict[str, Any]:
    return {
        "print_count": len(prints),
        "prints_with_unknown_contents": sum(one.has_unknown_contents for one in prints),
        "matched": {reason.field: reason.text for reason in reasons},
        "best_revisions": [
            OldRevision(
                part_id=part.part.id,
                part_name=part.part.name,
                revision_id=part.best.revision.id,
                revision_label=part.best.revision.label,
                fit=part.best.fit,
            )
            for part in parts
            if part.best
        ],
    }


class OldCount(BaseModel):
    value: str
    count: int


class OldFacets(BaseModel):
    materials: list[OldCount]


def old_facets(choices: FilterChoices) -> OldFacets:
    return OldFacets(
        materials=[
            OldCount(value=one.label, count=one.count) for one in choices.materials if one.count
        ]
    )


def with_old_names(
    query: LibraryQuery, *, material: str | None, last_outcome: PrintOutcome | None
) -> LibraryQuery:
    if material is not None:
        query = replace(query, materials=(material,))

    if last_outcome is not None:
        query = replace(query, last_results=(_RESULTS[last_outcome],))

    return query

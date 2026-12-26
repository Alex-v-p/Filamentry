"""Which entries were corrected later, also the parts of one entry about several prints.

"Accepted the estimates of 2 prints" is one entry, but each print is corrected by itself. The
correction then has that print as its target. The stored sentence stays as it is; the words
"corrected later" are only added to what is read (D9, "Results").
"""

import re
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import CorrectedCount, EntryItem, SentencePart, TextPart
from filamentry.activity.models import ActivityRecord
from filamentry.activity.undo import is_undone

_GRAMS = re.compile(r"\d[\d,]*(?:\.\d+)? g\b")
_CORRECTED = ", corrected later"


@dataclass(frozen=True)
class Corrections:
    """The corrections of one entry that still count."""

    newest_id: UUID | None = None
    # By what they are about.
    by_target: Mapping[UUID, UUID] = field(default_factory=dict)


def corrections_of(session: Session, rows: Sequence[ActivityRecord]) -> dict[UUID, Corrections]:
    """Of the entries that have any."""
    found: dict[UUID, list[tuple[UUID, UUID | None]]] = defaultdict(list)

    for corrected_id, correction_id, target_id in session.execute(
        select(ActivityRecord.corrects_event_id, ActivityRecord.id, ActivityRecord.target_id)
        .where(
            ActivityRecord.corrects_event_id.in_([row.id for row in rows]),
            ~is_undone(ActivityRecord),
        )
        .order_by(ActivityRecord.recorded_at, ActivityRecord.id)
    ):
        assert corrected_id is not None  # noqa: S101 - that is how they were found
        found[corrected_id].append((correction_id, target_id))

    return {
        corrected_id: Corrections(
            newest_id=corrections[-1][0],
            by_target={target: correction for correction, target in corrections if target},
        )
        for corrected_id, corrections in found.items()
    }


def corrected_items(
    items: Sequence[EntryItem], corrections: Corrections
) -> tuple[tuple[EntryItem, ...], CorrectedCount | None]:
    """For an entry without a target of its own: its items, and how many of them were corrected.

    The things that can be corrected are of one kind, the prints. No count: none of them was.
    """
    marked = tuple(
        replace(item, corrected_by_event_id=corrections.by_target.get(item.id)) for item in items
    )
    kinds = {item.kind for item in marked if item.corrected_by_event_id}
    things = [item for item in marked if item.kind in kinds]

    if not things:
        return marked, None

    corrected = [item for item in things if item.corrected_by_event_id]

    return marked, CorrectedCount(len(corrected), len(things))


def with_corrected_marks(
    detail: Sequence[SentencePart], items: Sequence[EntryItem]
) -> tuple[SentencePart, ...]:
    """ "Cable comb 22 g and Test clip 12.7 g, corrected later.", from "... Test clip 12.7 g."

    The line names each print with its grams, in the order of the items. When the numbers don't
    match, such as in a line that was cut off, it stays as it is: the count still tells.
    """
    kinds = {item.kind for item in items if item.corrected_by_event_id}
    things = [item for item in items if item.kind in kinds]
    amounts = sum(len(_GRAMS.findall(part.text)) for part in detail if isinstance(part, TextPart))

    if not things or amounts != len(things):
        return tuple(detail)

    in_order = iter(things)

    def marked(amount: re.Match[str]) -> str:
        is_corrected = next(in_order).corrected_by_event_id is not None

        return amount[0] + (_CORRECTED if is_corrected else "")

    return tuple(
        TextPart(_GRAMS.sub(marked, part.text)) if isinstance(part, TextPart) else part
        for part in detail
    )

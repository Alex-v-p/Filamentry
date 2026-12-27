"""Whether the last good print of a plate still says what the plate takes now (D2, route 23).

The same comparison as E6 of docs/design/D3.md, for a print that no figures were kept of. Nothing
is stored.
"""

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.imports.contracts import ChannelRequirement, LastPrint, PlateContent
from filamentry.imports.figure_catch_up import present_states
from filamentry.imports.figure_events import as_lines

# The plate of that moment is worked out in one place only.
from filamentry.imports.figure_last_print import _plate_at_start
from filamentry.imports.figures.events import LastPrintRecorded
from filamentry.imports.figures.facts import FigureSet, Origin
from filamentry.imports.figures.fold import apply
from filamentry.imports.figures.state import State

_PRINT = "last_print"


def is_as_printed(
    session: Session,
    plate_id: UUID,
    *,
    channels: Sequence[ChannelRequirement],
    contents: Sequence[PlateContent],
    started_at: datetime | None,
) -> bool:
    """False: the plate changed since that print started, or nobody can tell."""
    # Only the plate of that moment is asked for: the attempt and the time aren't looked at.
    print_ = LastPrint(
        attempt_id=UUID(int=0),
        channels=tuple(channels),
        duration_s=1,
        started_at=started_at,
        contents=tuple(contents),
    )
    figures = FigureSet(
        id=_PRINT,
        origin=Origin.LAST_PRINT,
        made_for=_plate_at_start(session, plate_id, print_),
        is_plate_known=started_at is not None,
        lines=as_lines(channels),
    )
    state = present_states(session, [plate_id])[plate_id]
    verdict = apply(state, LastPrintRecorded(figures), 0).verdict(_PRINT)

    # Its time can be unknown while its grams count.
    return verdict.state_of_grams is State.CURRENT

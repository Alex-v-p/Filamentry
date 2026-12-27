"""When the fit of a test print lets the plates that wait for it go: one rule for the plan while it
runs (``follow``), the calculation (``problem``) and the page with fit checks (``fit_checks``).
"""

from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Protocol
from uuid import UUID

from filamentry.planner.plan_contracts import FitCheckAnswer
from filamentry.printer.contracts import AttemptSummary


class _Try(Protocol):
    @property
    def copy_number(self) -> int: ...

    @property
    def try_number(self) -> int: ...


def print_fits(
    attempt: AttemptSummary | None,
    answers: Mapping[UUID, str],
    part_of: Callable[[UUID], UUID | None],
) -> bool:
    """At least one piece that isn't bad, and the owner said "Fits" for every part with one (D5,
    "Partly good"). A part without an answer keeps the others waiting.

    ``answers``: by part. ``part_of``: the part of a revision, None when nobody knows it any more.
    """
    # Then a new version is printed, also when the bad pieces are of another part.
    if attempt is None or FitCheckAnswer.DOES_NOT_FIT in answers.values():
        return False

    asked = {part_of(one.revision_id) for one in attempt.contents if one.good != 0} - {None}

    return bool(asked) and all(
        part_id is not None and answers.get(part_id) == FitCheckAnswer.FITS for part_id in asked
    )


def open_test[Run: _Try](runs: Iterable[Run], fits: Callable[[Run], bool]) -> Run | None:
    """The print of one plate whose fit still has to be checked. None: a print of it fits.

    ASSUMPTION(fit-of-copies): one print that fits is enough, however many copies there are. Of the
    first copy the last try counts.
    """
    tries: Sequence[Run] = list(runs)

    if not tries or any(fits(one) for one in tries):
        return None

    return min(tries, key=lambda one: (one.copy_number, -one.try_number))

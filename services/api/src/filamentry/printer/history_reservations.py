"""What the history of a print says about the reservations of its planned print, per spool."""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
from string.templatelib import Template

from filamentry.activity.contracts import LinkedItem, Wording
from filamentry.printer.history_format import amount


@dataclass(frozen=True)
class ReservedFilament:
    """What a planned print keeps of one spool."""

    spool: LinkedItem
    grams: Decimal


@dataclass(frozen=True)
class Reservations:
    """What a change of a print meant for the plan. Ending as usual isn't mentioned.

    ``kept`` stays reserved because it is unknown what the print used. ``returned`` had ended, and
    is reserved again. ``unused`` was reserved for a confirmed print that didn't use it: only that
    spool itself shows it.
    """

    kept: Sequence[ReservedFilament] = ()
    returned: Sequence[ReservedFilament] = ()
    unused: Sequence[ReservedFilament] = ()

    @property
    def lines(self) -> list[Wording]:
        lines: list[Wording] = []

        if self.kept:
            stays = "stays" if len(self.kept) == 1 else "stay"
            lines.append(
                t"{_amounts(self.kept)} {stays} reserved, because what it used is unknown."
            )

        if self.returned:
            verb = "is" if len(self.returned) == 1 else "are"
            lines.append(t"{_amounts(self.returned)} {verb} reserved again.")

        return lines

    @property
    def spools(self) -> tuple[LinkedItem, ...]:
        """With the line that each spool shows in its own history."""
        return (
            *(_with_line(one, "Its {} stays reserved") for one in self.kept),
            *(_with_line(one, "Its {} is reserved again") for one in self.returned),
            *(_with_line(one, "Not used. Its {} is free again") for one in self.unused),
        )


def _amounts(reserved: Sequence[ReservedFilament]) -> list[Template]:
    """ "150 g Black B B-05 and 9 g White W-02"."""
    return [t"{amount(one.grams)} {one.spool}" for one in reserved]


def _with_line(reserved: ReservedFilament, line: str) -> LinkedItem:
    """``line`` has {} where the grams go."""
    return replace(reserved.spool, detail=line.format(amount(reserved.grams)))

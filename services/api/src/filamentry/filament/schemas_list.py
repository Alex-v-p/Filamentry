"""The list of spools: what is asked and what it answers."""

from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, Field

from filamentry.core.quantities import Grams, UtcInstant
from filamentry.core.text import StorableText
from filamentry.filament.schemas_amounts import (
    EnteredGrams,
    LastWeighing,
    SlotRefOut,
    SpoolRefOut,
)
from filamentry.filament.schemas_spool import ObstacleOut
from filamentry.filament.why_not_free import PrintInTheWay, WhyNotFree
from filamentry.spools.schemas import AmountOut


class SpoolSort(StrEnum):
    PLAN = "plan"  # in the accepted plan first, then the rest, each by name
    NAME = "name"
    FREE = "free"  # most free to use
    LEAST = "least"  # least on the spool
    WEIGHED = "weighed"  # weighed longest ago
    ADDED = "added"  # last added


class ListView(BaseModel):
    """The address of the page. Different filters narrow, the values of one filter widen."""

    q: StorableText = Field(default="", max_length=200)
    material: tuple[str, ...] = Field(default=(), max_length=100)
    colour: tuple[str, ...] = Field(default=(), max_length=100)
    # At least this much free to use, as it is shown.
    free: EnteredGrams | None = None
    needs: bool = False  # only what needs weighing
    loaded: bool = False  # only what is in the printer
    usedup: bool = False  # also gives the used up spools
    sort: SpoolSort = SpoolSort.PLAN

    @property
    def is_narrowed(self) -> bool:
        return bool(
            self.q.strip()
            or self.material
            or self.colour
            or self.free is not None
            or self.needs
            or self.loaded
        )


class SpoolRow(BaseModel):
    """``is_before_running_print``: a running print uses it, and it was last weighed before that."""

    spool: SpoolRefOut
    brand: str | None
    amount: AmountOut
    reserved_plates: int
    cannot_be_used_up: ObstacleOut | None
    last_weighing: LastWeighing | None
    needs_weighing: bool
    why_not_free: WhyNotFree | None
    is_before_running_print: bool
    slot: SlotRefOut | None


class UsedUpRow(BaseModel):
    spool: SpoolRefOut
    brand: str | None
    amount: AmountOut
    retired_at: UtcInstant


class Choice(BaseModel):
    """A value of a filter, with the number of spools it would leave."""

    value: str
    count: int


class ListChoices(BaseModel):
    """Counts follow the search and the other choices, never the choice itself."""

    everything: int
    materials: list[Choice]
    colours: list[Choice]
    needs_weighing: int
    loaded: int


class NotCounted(BaseModel):
    spool: SpoolRefOut
    reason: WhyNotFree


class ListTotal(BaseModel):
    """Only when the filters leave one material and one colour. Whole grams, each rounded down.

    ``free_g`` and ``most_on_one_g`` null: of no spool is a free amount known, because each is
    unknown or can't be used now. ``is_about``: a rough, estimated or at most amount is in it.
    """

    material: str
    colour_name: str
    free_g: Grams | None
    most_on_one_g: Grams | None
    is_about: bool
    not_counted: list[NotCounted]


class FilamentList(BaseModel):
    unassigned_print_ids: list[UUID] = Field(default_factory=list)
    """At most 500 spools; ``total`` is how many match.

    ``counts_own_only``: as soon as there is a spool of the owner's own, every count and total
    leaves the samples out, and ``sample_spools`` says how many. The rows keep them.
    """

    items: list[SpoolRow]
    total: int
    spools_in_use: int
    matching: int
    matching_samples: int
    counts_own_only: bool
    sample_spools: int
    choices: ListChoices
    free_total: ListTotal | None
    in_the_way: list[PrintInTheWay]
    used_up_count: int
    used_up: list[UsedUpRow]

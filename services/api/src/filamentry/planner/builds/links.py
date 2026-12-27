""" "Prints after" and fit checks of one project, by plate.

"Prints after" is order; a fit check is order plus waiting. Setting a check also sets the order,
and taking the order away takes the waiting away (D5, "While the plan runs").
"""

from collections import defaultdict
from collections.abc import Collection, Iterable
from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.planner.models import ProjectPlateRow
from filamentry.planner.plan_contracts import LinkKind
from filamentry.planner.plan_models import PlateLinkRow
from filamentry.planner.schemas_draft import AfterChange, DraftChange, FitCheckChange

type _Pair = tuple[UUID, UUID]  # the plate before, the plate after


@dataclass
class Links:
    order: set[_Pair] = field(default_factory=set)
    waiting: set[_Pair] = field(default_factory=set)

    @classmethod
    def read(cls, session: Session, project_id: UUID) -> Links:
        plates = {
            row.id: row.plate_id
            for row in session.scalars(
                select(ProjectPlateRow).where(ProjectPlateRow.project_id == project_id)
            )
        }
        found = cls()

        for link in session.scalars(
            select(PlateLinkRow).where(PlateLinkRow.after_id.in_(plates.keys()))
        ):
            pair = (plates[link.before_id], plates[link.after_id])
            (found.waiting if link.kind == LinkKind.FIT else found.order).add(pair)

        return found

    def with_changes(self, changes: Iterable[DraftChange]) -> Links:
        """In the draft both fields of a link are changed together, so their order says nothing."""
        now = Links(set(self.order), set(self.waiting))
        wanted = list(changes)

        for one in wanted:
            if isinstance(one, AfterChange):
                now.set_after(one.plate_id, one.after_plate_ids)

        for one in wanted:
            if isinstance(one, FitCheckChange):
                now.set_waiting(one.plate_id, one.waiting_plate_ids)

        return now

    def after(self, plate_id: UUID) -> set[UUID]:
        return {before for before, after in self.order if after == plate_id}

    def waiting_for(self, plate_id: UUID) -> set[UUID]:
        """The plates that wait for the fit check of this one."""
        return {after for before, after in self.waiting if before == plate_id}

    def checks_before(self, plate_id: UUID) -> set[UUID]:
        """The plates whose fit check this one waits for."""
        return {before for before, after in self.waiting if after == plate_id}

    def set_after(self, plate_id: UUID, before_ids: Collection[UUID]) -> None:
        self.order = {pair for pair in self.order if pair[1] != plate_id}
        self.order |= {(before, plate_id) for before in before_ids}
        self.waiting = {
            pair for pair in self.waiting if pair[1] != plate_id or pair[0] in before_ids
        }

    def set_waiting(self, plate_id: UUID, waiting_ids: Collection[UUID]) -> None:
        self.waiting = {pair for pair in self.waiting if pair[0] != plate_id}
        self.waiting |= {(plate_id, waiting) for waiting in waiting_ids}
        self.order |= {(plate_id, waiting) for waiting in waiting_ids}

    def without(self, plate_id: UUID) -> Links:
        """Plates that waited for it go on."""
        return Links(
            {pair for pair in self.order if plate_id not in pair},
            {pair for pair in self.waiting if plate_id not in pair},
        )

    def followers(self, plate_id: UUID) -> set[UUID]:
        """Every plate that comes after this one, also by way of others."""
        next_ones: defaultdict[UUID, set[UUID]] = defaultdict(set)

        for before, after in self.order | self.waiting:
            next_ones[before].add(after)

        found: set[UUID] = set()
        to_look_at = [plate_id]

        while to_look_at:
            for following in next_ones[to_look_at.pop()] - found:
                found.add(following)
                to_look_at.append(following)

        return found

    @property
    def has_circle(self) -> bool:
        return any(
            before in self.followers(after) or before == after
            for before, after in self.order | self.waiting
        )

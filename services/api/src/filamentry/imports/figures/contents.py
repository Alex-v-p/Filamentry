"""What is on a plate: which parts, in which revision, and how many copies of each.

The one owner of "copies of a part on this plate". They are worked out from what the project, or
else the owner, said is on the plate, and from the changes made here that still stand. So parts that
are merged, split or linked later, and any undo, never leave an old number behind.
"""

from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace

from filamentry.imports.figures.compare_objects import is_same_scale, is_same_side
from filamentry.imports.figures.facts import Placement, PlateObject, copies_of


@dataclass(frozen=True)
class CopiesSet:
    """The number of copies that the owner set for a part."""

    part: str
    copies: int
    # Of that part. The number stays with them when the part is merged or split.
    revisions: frozenset[str] = frozenset()


@dataclass(frozen=True)
class _Piece:
    """What was said about one revision."""

    revision: str
    part: str
    copies: int


@dataclass(frozen=True)
class Parts:
    """What is known of the parts by now, whatever a file called them."""

    # Of every revision that was ever named here, also one without a shape.
    part_of: Mapping[str, str] = field(default_factory=dict)
    # The revision per part, for the parts of which it was said.
    in_use: Mapping[str, str] = field(default_factory=dict)
    copies_set: tuple[CopiesSet, ...] = ()
    # Every part that a revision here ever was, and the ones that were merged into those.
    ever_known: frozenset[str] = frozenset()
    # The ones among them that a split made, and that weren't merged since.
    made_by_split: frozenset[str] = frozenset()

    @property
    def known(self) -> frozenset[str]:
        """The parts that a revision can go back to."""
        return self.ever_known.union(self.part_of.values()) - self.made_by_split

    def split_off(self, parts: Mapping[str, str], merged: Collection[str] = ()) -> frozenset[str]:
        """The revisions that go to a part that the plate never knew, so it was split off.

        ``merged``: parts that are one with a part here now. Theirs go along and aren't split off.

        A part that it did know is a merge that is undone: then what was there before counts again.
        A split that is undone and then put back is a split once more.
        """
        return frozenset(
            revision
            for revision, part in parts.items()
            if part not in self.known and self.part_of.get(revision) not in merged
        )

    def contents(self, told: Sequence[PlateObject]) -> tuple[PlateObject, ...]:
        """One entry per part and revision, with the copies as they are now."""
        pieces = self._pieces(told)
        copies = {one.revision: one.copies for one in pieces}

        for entry in self.copies_set:
            copies |= _shared(entry.copies, self._covered(entry, told))

        return as_contents(
            [
                PlateObject(
                    (Placement(copies[one.revision]),),
                    part=one.part,
                    revision=self._revision_now(one),
                )
                for one in pieces
                if copies[one.revision]
            ]
        )

    def merged_pieces(self, told: Sequence[PlateObject]) -> tuple[PlateObject, ...]:
        """The parts that were merged here apart, as a file still lists them."""
        pieces = self._pieces(told)
        number = Counter(one.part for one in pieces)

        return tuple(
            PlateObject((Placement(one.copies),), part=one.part, revision=one.revision)
            for one in pieces
            if number[one.part] > 1
        )

    # --- Numbers set here ---

    def copies_here(self, told: Sequence[PlateObject]) -> dict[str, int]:
        """The number per part, for the parts that the owner set one for."""
        total: dict[str, int] = {}

        for one in self.contents(told):
            total[one.part or ""] = total.get(one.part or "", 0) + one.copies

        found: dict[str, int] = {}

        for entry in self.copies_set:
            covered = self._covered(entry, told)

            if covered:
                found |= {part: total[part] for part in self._numbers(entry, told)}
            else:
                # A part that isn't on the plate at the moment keeps its number.
                found.setdefault(self._part_now(entry), entry.copies)

        return found

    def with_copies_set(
        self, told: Sequence[PlateObject], copies: Mapping[str, int]
    ) -> tuple[CopiesSet, ...]:
        """The numbers set until now, and these in place of the ones for the same parts."""
        new = tuple(
            CopiesSet(part, number, self._revisions_of(part)) for part, number in copies.items()
        )

        return (*self.without_copies_of(told, copies.keys()), *new)

    def without_copies_of(
        self, told: Sequence[PlateObject], parts: Collection[str]
    ) -> tuple[CopiesSet, ...]:
        """The numbers of the other parts, also where one number was about both."""
        kept: list[CopiesSet] = []

        for entry in self.copies_set:
            now = {self.part_of.get(one, entry.part) for one in entry.revisions} or {entry.part}

            if not now & set(parts):
                kept.append(entry)
                continue

            kept += [
                CopiesSet(part, number, entry.revisions & self._revisions_of(part))
                for part, number in self._numbers(entry, told).items()
                if part not in parts
            ]

        return tuple(kept)

    def copies_set_for(
        self, told: Sequence[PlateObject], new: Sequence[PlateObject]
    ) -> tuple[CopiesSet, ...]:
        """The numbers, for when ``new`` takes the place of ``told``.

        A part can have a number for one of its pieces only, after a merge. When the new file no
        longer tells these pieces apart, the number is about the whole part.
        """
        set_for = {one for entry in self.copies_set for one in entry.revisions}
        still_told = {one.revision for one in new}
        parts = {
            one.part
            for one in self._pieces(told)
            if one.revision not in set_for and one.revision not in still_told
        }
        whole = {part: copies for part, copies in self.copies_here(told).items() if part in parts}

        return self.with_copies_set(told, whole) if whole else self.copies_set

    def _numbers(self, entry: CopiesSet, told: Sequence[PlateObject]) -> dict[str, int]:
        """Per part that the number is about by now. Empty: it doesn't count at the moment."""
        covered = self._covered(entry, told)
        shared = _shared(entry.copies, covered)
        numbers: dict[str, int] = {}

        for one in covered:
            if one.revision in shared:
                numbers[one.part] = numbers.get(one.part, 0) + shared[one.revision]

        return numbers

    def _covered(self, entry: CopiesSet, told: Sequence[PlateObject]) -> list[_Piece]:
        return [one for one in self._pieces(told) if one.revision in entry.revisions]

    def _part_now(self, entry: CopiesSet) -> str:
        now = {self.part_of[one] for one in entry.revisions if one in self.part_of}

        return entry.part if entry.part in now or not now else min(now)

    def _revisions_of(self, part: str) -> frozenset[str]:
        return frozenset(one for one, its_part in self.part_of.items() if its_part == part)

    def with_revisions(self, parts: Mapping[str, str]) -> Parts:
        """More is known about which part each revision is. A number that was set for a part also
        counts for a new revision of it."""
        part_of = {**self.part_of, **parts}
        new = {revision for revision in parts if revision not in self.part_of}
        copies_set = tuple(
            replace(
                one,
                revisions=one.revisions
                | {revision for revision in new if parts[revision] == self._part_now(one)},
            )
            for one in self.copies_set
        )

        ever_known = self.ever_known.union(self.part_of.values(), parts.values())

        return replace(self, part_of=part_of, copies_set=copies_set, ever_known=ever_known)

    def with_merged(self, merged: Collection[str], made_by_split: Collection[str]) -> Parts:
        """Parts that are one with a part here by now, and parts that a split made."""
        return replace(
            self,
            ever_known=self.ever_known.union(merged),
            made_by_split=self.made_by_split.union(made_by_split).difference(merged),
        )

    # --- What was told ---

    def _pieces(self, told: Sequence[PlateObject]) -> list[_Piece]:
        pieces: dict[str, _Piece] = {}

        for one in told:
            part = self.part_of.get(one.revision or "", one.part)

            if one.revision is None or part is None:
                continue

            before = pieces.get(one.revision)
            copies = one.copies + (before.copies if before else 0)
            pieces[one.revision] = _Piece(one.revision, part, copies)

        return list(pieces.values())

    def _revision_now(self, piece: _Piece) -> str:
        in_use = self.in_use.get(piece.part)

        # It can belong to another part since.
        if in_use is None or self.part_of.get(in_use, piece.part) != piece.part:
            return piece.revision

        return in_use


def _shared(copies: int, covered: Sequence[_Piece]) -> dict[str, int]:
    """The number over the pieces that it was set for, by revision. Empty: what was told counts."""
    told = sum(one.copies for one in covered)

    if told == copies or not covered:
        return {one.revision: one.copies for one in covered}

    if len({one.part for one in covered}) == 1:
        # Several revisions of one part become the one in use anyway.
        rest = {one.revision: 0 for one in covered}

        return {**rest, covered[0].revision: copies}

    # They were one part when it was set. Nobody knows how many of each when it doesn't divide.
    if any(one.copies * copies % told for one in covered):
        return {}

    return {one.revision: one.copies * copies // told for one in covered}


def as_contents(objects: Sequence[PlateObject]) -> tuple[PlateObject, ...]:
    """One entry per part and revision. How the copies lie is for the project to say."""
    copies: dict[tuple[str | None, str | None], int] = {}

    for one in objects:
        key = (one.part, one.revision)
        copies[key] = copies.get(key, 0) + one.copies

    return tuple(
        PlateObject((Placement(number),), part=part, revision=revision)
        for (part, revision), number in copies.items()
        if part and revision
    )


# --- Over the objects of a part -------------------------------------------------------------------


def with_copies(
    objects: Sequence[PlateObject], contents: Sequence[PlateObject]
) -> tuple[PlateObject, ...]:
    """The objects of a file, or of a revision, in the numbers that are on the plate."""
    wanted = {(one.part, one.revision): one.copies for one in contents}
    of_part: dict[tuple[str | None, str | None], list[PlateObject]] = {}

    for one in objects:
        of_part.setdefault((one.part, one.revision), []).append(one)

    changed = {
        key: spread(group, wanted[key])
        for key, group in of_part.items()
        if key in wanted and sum(one.copies for one in group) != wanted[key]
    }

    if not changed:
        return tuple(objects)

    return tuple(one for key, group in of_part.items() for one in changed.get(key, tuple(group)))


def spread(objects: Sequence[PlateObject], copies: int) -> tuple[PlateObject, ...]:
    """The copies of a part over its objects, each with the same share as before.

    Copies of one object with another scale, or on another side, have a share of their own. When
    that gives no whole numbers nobody knows how many there are of each. Then the part is one entry
    without a shape, which is never the same as a part with shapes.
    """
    before = sum(one.copies for one in objects)

    if before == copies or not objects:
        return tuple(objects)

    alike = _alike(objects)

    if any(one.copies * copies % before for one in alike):
        first = objects[0]
        total = PlateObject(
            (Placement(copies, scale=None),),
            accepted=frozenset(one.shape for one in objects if one.shape),
            part=first.part,
            revision=first.revision,
        )

        return (total,)

    return tuple(
        replace(one, placements=copies_of(one.placements, one.copies * copies // before))
        for one in alike
    )


def _alike(objects: Sequence[PlateObject]) -> list[PlateObject]:
    """One entry, with one placement, for all copies that print the same."""
    alike: list[PlateObject] = []

    for entry in objects:
        for placement in entry.placements:
            one = replace(entry, placements=(placement,))
            index = next(
                (index for index, other in enumerate(alike) if _prints_the_same(one, other)), None
            )

            if index is None:
                alike.append(one)
            else:
                [there] = alike[index].placements
                more = replace(there, copies=there.copies + placement.copies)
                alike[index] = replace(alike[index], placements=(more,))

    return alike


def _prints_the_same(one: PlateObject, other: PlateObject) -> bool:
    [placement], [there] = one.placements, other.placements
    # What only one of them says could be another scale or side.
    is_said_of_both = (placement.scale is None) == (there.scale is None) and (
        placement.down is None
    ) == (there.down is None)

    return (
        replace(one, placements=(), name=None) == replace(other, placements=(), name=None)
        and is_said_of_both
        and is_same_scale(placement, there)
        and is_same_side(placement, there)
    )

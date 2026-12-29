"""What the form of a print asks about its spools, and which of that a save leaves open.

The one rule: every save that books or keeps a result adds an open line for each spool, known or
not, that the form asks about and that the lines say nothing about. Leaving it out isn't the same as
0 g, so it stays held (D4, "Unknown spool" and "Spool changed in the middle of a print"). Only a
spool that the owner replaced by another one on its line is answered. The ledger and the kept forms
only ever get the whole answer.
"""

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from uuid import UUID

from filamentry.core.signals import Provenance
from filamentry.spools.contracts import ShownSpool, UsageLine
from filamentry.spools.print_contracts import PrintSpool


@dataclass(frozen=True)
class FormPlaces:
    """``in_print``: the spools of the print, with an unknown one for every slot, or filament, of
    which nobody knows the spool. ``saved``: what the form opens with. ``answered``: unknown spools
    that the form leaves out, because the spool that it does have is the answer. ``is_draft``: the
    form of a print that is being logged."""

    in_print: tuple[PrintSpool, ...] = ()
    saved: tuple[UsageLine, ...] = ()
    answered: tuple[PrintSpool, ...] = ()
    is_draft: bool = False

    def left_out(self, lines: Sequence[UsageLine]) -> list[PrintSpool]:
        """The spools from the slots of the print that it asks for, and that these lines say
        nothing about.

        A line with a spool that the form didn't have answers for one that it did: the owner
        replaced it. So does "Unknown spool" in its place, which holds that spool by itself. One
        that was saved with 0 g has its answer already (D4, criterion 58). While a print is being
        logged the owner only says which spool it was, so that is an answer for all of them.
        """
        if self.is_draft:
            return []

        answered = {line.spool_id for line in lines}
        answered |= {line.spool_id for line in self.saved if line.grams == 0}
        saved = {line.spool_id: line for line in self.saved if line.spool_id is not None}
        asked = {place.spool_id: place for place in self._only_saved() if place.spool_id}
        asked |= {place.spool_id: place for place in self.in_print if place.spool_id}
        missing = [place for spool_id, place in asked.items() if spool_id not in answered]
        added = [line for line in lines if line.spool_id and line.spool_id not in asked]
        # A new spool names an unknown one first.
        gaps = [place for place in (*self.in_print, *self._only_saved()) if place.spool_id is None]
        still_unknown = [line for line in lines if line.spool_id is None]
        named_gaps = len(gaps) - len(self._open_gaps(lines)) - len(still_unknown)
        replaced = max(0, len(added) - max(0, named_gaps))
        channels = {line.channel for line in added}
        missing = _without_unknown(missing, gaps, lines)

        def likely_replaced(place: PrintSpool) -> tuple[bool, bool, bool]:
            """The same slot goes first, then a line that was saved before, with grams."""
            line = None if place.spool_id is None else saved.get(place.spool_id)

            return place.channel not in channels, line is None, line is None or line.grams is None

        left = sorted(missing, key=likely_replaced)[replaced:]

        return [place for place in left if place.slot_kind is not None]

    def replaced(self, lines: Sequence[UsageLine]) -> set[UUID]:
        """The spools of the form that the owner replaced by others. ``lines``: from
        ``with_open_lines``. None while a line is unknown, because it can be any of them."""
        if any(line.spool_id is None and line.grams != 0 for line in lines):
            return set()

        asked = {place.spool_id for place in self.in_print} | {one.spool_id for one in self.saved}
        named = {line.spool_id for line in lines}

        return {spool_id for spool_id in asked - named if spool_id is not None}

    def named_first(self, lines: Sequence[UsageLine]) -> set[UUID]:
        """The spools on these lines that the form didn't have, so that the owner names now."""
        asked = {place.spool_id for place in self.in_print} | {one.spool_id for one in self.saved}

        return {line.spool_id for line in lines if line.spool_id is not None} - asked

    def unanswered(self, lines: Sequence[UsageLine]) -> list[PrintSpool]:
        """The unknown spools of the print that none of these lines is about."""
        return _unanswered(self.in_print, lines, self._swapped_in())

    def _swapped_in(self) -> set[UUID | None]:
        """Of a print without a named spool, those that were put in a slot during it. Each can be
        the unknown spool that the form asks for. Only a print logged by hand has both."""
        if any(line.spool_id is not None for line in self.saved):
            return set()

        return {place.spool_id for place in self.in_print if place.in_slot_from is not None}

    def shown(self, lines: Sequence[UsageLine]) -> tuple[ShownSpool, ...]:
        """For the ledger: a later change of a slot asks only for what this form had no answer for.
        ``lines``: what was saved with it."""
        with_grams = {line.spool_id for line in lines if line.grams is not None}
        says_something = [
            line for line in lines if line.spool_id is not None or line.grams is not None
        ]
        open_gaps = self.unanswered(says_something)
        in_slots = {place.spool_id for place in self.in_print}

        return (
            *(
                ShownSpool(
                    place.spool_id,
                    place.slot_kind,
                    place.channel,
                    place not in open_gaps
                    if place.spool_id is None
                    else place.spool_id in with_grams,
                )
                for place in self.in_print
            ),
            *(
                ShownSpool(place.spool_id, place.slot_kind, place.channel, is_answered=True)
                for place in self.answered
            ),
            # What the owner added to it.
            *(
                ShownSpool(line.spool_id, None, line.channel, line.grams is not None)
                for line in lines
                if line.spool_id not in in_slots
            ),
        )

    def with_open_lines(self, lines: Sequence[UsageLine]) -> tuple[UsageLine, ...]:
        """These lines, and an open one for every spool of the form that they leave out. One of a
        slot that was saved with 0 g keeps that line, which is its answer."""
        answered = self._answered_with_nothing(lines)
        saved_spools = {line.spool_id for line in self.saved if not line.from_slot_uncertainty}
        left_out = {
            (place.spool_id, place.channel): (
                place.from_uncertain_swap and place.spool_id not in saved_spools
            )
            for place in self.left_out(lines)
        }
        left_out.update({(None, place.channel): False for place in self._open_gaps(lines)})

        return (
            *lines,
            *answered,
            *(
                UsageLine(
                    spool_id, channel, None, Provenance.MANUAL, from_slot_uncertainty=provisional
                )
                for (spool_id, channel), provisional in left_out.items()
            ),
        )

    def _answered_with_nothing(self, lines: Sequence[UsageLine]) -> list[UsageLine]:
        """The saved lines of 0 g that these leave out, of spools from the slots of the print."""
        named = {line.spool_id for line in lines}
        in_slots = {place.spool_id for place in self.in_print if place.slot_kind is not None}

        return [
            line
            for line in self.saved
            if line.grams == 0
            and line.spool_id is not None
            and line.spool_id in in_slots
            and line.spool_id not in named
        ]

    def _open_gaps(self, lines: Sequence[UsageLine]) -> list[PrintSpool]:
        """The unknown spools of the whole form, also of its saved lines, without an answer."""
        return [*self.unanswered(lines), *_unanswered(self._only_saved(), lines)]

    def _only_saved(self) -> list[PrintSpool]:
        """The saved lines, with those for an unknown spool that the print itself doesn't have any
        more: its slot can be known by now, but the form still shows the line."""
        in_print = [place for place in self.in_print if place.spool_id is None]

        return [
            PrintSpool(line.spool_id, None, line.channel, None, None)
            for line in self.saved
            if line.spool_id is not None or _unanswered(in_print, [line]) == in_print
        ]


# A form that asks nothing: the lines are those of an earlier save, exactly as they were.
NOTHING_ASKED = FormPlaces()


def _without_unknown(
    missing: Sequence[PrintSpool], gaps: Sequence[PrintSpool], lines: Sequence[UsageLine]
) -> list[PrintSpool]:
    """The known spools that are left out, without those that the owner changed to "Unknown spool".

    Such a line is about an unknown spool of the form first. 0 g on it says that there was no other
    spool, so it says nothing about a known one.
    """
    numbers = {gap.channel for gap in gaps}
    unknown = [line for line in lines if line.spool_id is None and line.grams != 0]
    in_place_of_a_known_one = sorted(unknown, key=lambda line: line.channel not in numbers)
    left = list(missing)

    for line in in_place_of_a_known_one[len(gaps) :]:
        changed = next(
            (
                one
                for one in left
                if None in (one.channel, line.channel) or one.channel == line.channel
            ),
            None,
        )

        if changed is not None:
            left.remove(changed)

    return left


def _unanswered(
    places: Sequence[PrintSpool],
    lines: Sequence[UsageLine],
    swapped_in: Collection[UUID | None] = (),
) -> list[PrintSpool]:
    """The unknown spools among ``places`` that no line is about.

    A line answers with "Unknown spool", or with the spool that the owner chose. One that names a
    slot is about that slot. The spool holder has no number, so a line with another number can be
    about it. A spool without a slot answers for one filament, never for all of them. A known spool
    of the form is its own answer; one of ``swapped_in`` can be an unknown one without a slot too.
    """
    # "Unknown spool" without a slot can be any of them, and 0 g says that there was no other spool.
    if any(line.spool_id is None and line.channel is None for line in lines):
        return []

    known = {place.spool_id for place in places if place.spool_id is not None}
    gaps = [place for place in places if place.spool_id is None]
    numbers = {place.channel for place in gaps} - {None}
    left = [gap for gap in gaps if gap.channel is None or not _names_its_spool(gap, places, lines)]
    spare = [
        line
        for line in lines
        if line.channel not in numbers
        and (line.spool_id not in known or line.spool_id in swapped_in)
    ]

    # Those with a number first: they can only be about a filament without one.
    for line in sorted(spare, key=lambda one: one.channel is None):
        answered = next(
            (
                gap
                for gap in left
                if (line.channel is None or gap.channel is None)
                and (line.spool_id not in swapped_in or gap.slot_kind is None)
            ),
            None,
        )

        if answered is not None:
            left.remove(answered)

    return left


def _names_its_spool(
    gap: PrintSpool, places: Sequence[PrintSpool], lines: Sequence[UsageLine]
) -> bool:
    """The spool of another slot can be the unknown one too, when its line names this slot."""
    in_this_slot = {
        place.spool_id
        for place in places
        if place.spool_id is not None
        and (place.slot_kind, place.channel) == (gap.slot_kind, gap.channel)
    }

    return any(line.channel == gap.channel and line.spool_id not in in_this_slot for line in lines)

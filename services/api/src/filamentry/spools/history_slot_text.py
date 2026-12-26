"""The sentences of the history about what is in a slot, as in docs/design/D9.md."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from filamentry.activity.contracts import Actor, LinkedItem
from filamentry.activity.sentences import moment
from filamentry.spools.contracts import SlotKind
from filamentry.spools.history_format import (
    into_slot,
    joined,
    out_of_slot,
    slot_name,
    slot_title,
    spool_item,
    when_earlier,
    who,
)
from filamentry.spools.history_text import Words
from filamentry.spools.models import Spool


@dataclass(frozen=True)
class SlotContent:
    """What a slot held. ``known`` False: nobody had said; else without a spool it was empty."""

    known: bool
    spool: Spool | None = None
    since: datetime | None = None
    since_unknown: bool = False  # "I don't know": ``since`` is when that was saved

    @property
    def called(self) -> LinkedItem | str:
        if self.spool is not None:
            return spool_item(self.spool)

        return "empty" if self.known else "unknown"


@dataclass(frozen=True)
class SlotMove:
    """One slot, from one content to another. ``left_slots``: where the new spool came from."""

    kind: SlotKind
    channel: int | None
    before: SlotContent
    after: SlotContent
    since: datetime
    left_slots: Sequence[tuple[SlotKind, int | None]] = ()


def slot_changed(actor: Actor, move: SlotMove) -> Words:
    title = slot_title(move.kind, move.channel)
    since = when_earlier("Since", move.since)
    before, after = move.before.spool, move.after.spool

    if after is not None:
        put = into_slot(move.kind, move.channel)
        came_from = [
            t"{slot_title(kind, channel)}: {spool_item(after)} to {_left_as(kind)}."
            for kind, channel in move.left_slots
        ]
        # Several spools can be in an unknown slot, so nothing made room there.
        swapped = (
            None
            if move.kind is SlotKind.UNKNOWN
            else t"{title}: {move.before.called} to {spool_item(after)}."
        )

        return Words(
            sentence=t"Put {spool_item(after)} {put}",
            detail=joined([swapped, *came_from, since]),
            items=(spool_item(after, f"{who(actor)} put it {put}"), *_taken_out(actor, move)),
        )

    if before is not None and (move.after.known or move.kind is SlotKind.UNKNOWN):
        return Words(
            sentence=t"Took {spool_item(before)} {out_of_slot(move.kind, move.channel)}",
            detail=joined(
                [
                    t"{title}: {spool_item(before)} to empty." if move.after.known else None,
                    since,
                ]
            ),
            items=_taken_out(actor, move),
        )

    return Words(
        sentence=t"Set {slot_name(move.kind, move.channel)} to {move.after.called}",
        detail=joined([t"{title}: {move.before.called} to {move.after.called}.", since]),
        items=_taken_out(actor, move),
    )


def _left_as(kind: SlotKind) -> str:
    """What a slot is once its spool moved to another one."""
    return "unknown" if kind is SlotKind.UNKNOWN else "empty"


def _taken_out(actor: Actor, move: SlotMove) -> tuple[LinkedItem, ...]:
    """The history of the spool that was in the slot."""
    if move.before.spool is None:
        return ()

    slot = slot_name(move.kind, move.channel)

    if move.after.known or move.kind is SlotKind.UNKNOWN:
        own = f"{who(actor)} took it {out_of_slot(move.kind, move.channel)}"
    else:
        own = f"{who(actor)} set {slot} to unknown"

    return (spool_item(move.before.spool, own),)


def slot_start_changed(
    actor: Actor, move: SlotMove, moved_print: LinkedItem | None = None
) -> Words:
    """The same content, but with another answer about since when.

    ``moved_print``: the print that moves to another spool because of it.
    """
    assert move.before.since is not None  # noqa: S101 - what is in the slot now is recorded
    spool = move.after.spool
    slot = into_slot(move.kind, move.channel)
    before, after = _start_of(move.before), _start_of(move.after)
    # "Just now" that became the same time, entered.
    times = f"Since {after}." if before == after else f"{before} to {after}."
    prints = () if moved_print is None else (moved_print,)

    if spool is None:
        return Words(
            sentence=t"Changed since when {slot_name(move.kind, move.channel)} is empty",
            detail=times,
            items=prints,
        )

    own = spool_item(spool, f"{who(actor)} changed since when it is {slot}")

    return Words(
        sentence=t"Changed since when {spool_item(spool)} is {slot}",
        detail=times,
        items=(own, *prints),
    )


def _start_of(content: SlotContent) -> str:
    if content.since is None or content.since_unknown:
        return "unknown"

    return moment(content.since)

"""The material or colour that a file doesn't name, as the owner says it ("Set colour" in D1).

A colour that the slicer gave as a code only is named too: the app shows the name of the nearest
swatch, so the owner can't call it something else. Only the names change. Grams, time, where the
figures came from, the sliced file, whether they are old and the colour-change waste all stay: an
estimate of the slicer stays the slicer's, and one of a file without a shape still waits to be
confirmed. The stored channel says which names the owner entered: those can change again, the names
of the file can't.
"""

from collections.abc import Collection, Sequence
from dataclasses import replace
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.core.clock import utc_now
from filamentry.core.colours import colour_name
from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.core.signals import Provenance
from filamentry.imports import history, history_text, plates, undo_values
from filamentry.imports.contracts import ChannelRequirement
from filamentry.imports.manual import load_plate
from filamentry.imports.models import Estimate, Plate
from filamentry.imports.values import channel_from_json, channel_to_json, total_conflict

_ENTERED = "entered"
_NAMES = ("material", "colour_name")
_COLOUR = "colour_name"


def set_filament_names(
    session: Session, actor: Actor, plate_id: UUID, names: Sequence[ChannelRequirement]
) -> UUID:
    """``names``: per channel what the owner chose; their grams are not looked at.

    What isn't given stays as it is. Returns the estimate that counts now; saying the same again
    changes nothing.
    """
    plate = load_plate(session, plate_id, lock=True)
    current = plates.current_estimate(session, plate_id)

    if current is None:
        raise ConflictError("This plate has no estimate yet.", code="no_estimate")

    before = [channel_from_json(data) for data in current.channels]
    after = _named(before, names, _names_of_the_file(current))

    if after == before:
        return current.id

    estimate = _copy_with(session, current, after)
    _record(session, actor, plate, current, estimate, before, after)

    return estimate.id


def _names_of_the_file(estimate: Estimate) -> set[tuple[int, str]]:
    """Channel and field of every name that the slicer gave, so not the owner."""
    if estimate.source != Provenance.SLICER:
        return set()

    found = set()

    for data in estimate.channels:
        given = {
            "material": data.get("material"),
            _COLOUR: colour_name(data.get(_COLOUR), data.get("colour_hex")),
        }
        found |= {
            (data["channel"], name)
            for name in _NAMES
            if given[name] is not None and name not in data.get(_ENTERED, ())
        }

    return found


def _named(
    channels: Sequence[ChannelRequirement],
    names: Sequence[ChannelRequirement],
    of_the_file: Collection[tuple[int, str]],
) -> list[ChannelRequirement]:
    # A plate with only a total is printed in one filament, which nothing was said about yet.
    by_channel = {one.channel: one for one in channels} or {
        1: ChannelRequirement(1, None, None, None, None)
    }

    for chosen in names:
        old = by_channel.get(chosen.channel)

        if old is None:
            raise InvalidInputError("This plate has no filament with that number.")

        if chosen.colour_hex is not None and chosen.colour_name is None:
            raise InvalidInputError("Choose the name of the colour too.")

        # The slicer worked the grams out for the filament that it names.
        if (old.channel, "material") in of_the_file and chosen.material not in (None, old.material):
            raise _named_by_file()

        if (old.channel, _COLOUR) in of_the_file and chosen.colour_name is not None:
            if not _is_shown_as(old, chosen.colour_name):
                raise _named_by_file()

            # The file says it already, and its own code of the colour stays.
            chosen = replace(chosen, colour_name=None, colour_hex=None)

        new = replace(
            old,
            material=chosen.material or old.material,
            colour_name=chosen.colour_name or old.colour_name,
            colour_hex=_hex_after(old, chosen),
        )

        by_channel[chosen.channel] = new

    changed = list(by_channel.values())

    return changed if changed != [ChannelRequirement(1, None, None, None, None)] else []


def _named_by_file() -> ConflictError:
    return ConflictError(
        "The file already names this filament. Change it in the slicer, or enter your own figures.",
        code="named_by_file",
    )


def _is_shown_as(channel: ChannelRequirement, name: str) -> bool:
    """Whether the app calls the colour of this filament by this name."""
    shown = colour_name(channel.colour_name, channel.colour_hex)

    return shown is not None and " ".join(name.split()).casefold() == shown.casefold()


def _hex_after(old: ChannelRequirement, chosen: ChannelRequirement) -> str | None:
    """A known code stays, unless it belongs to a colour of another name."""
    if chosen.colour_hex is not None:
        return chosen.colour_hex

    if chosen.colour_name is not None and not _is_shown_as(old, chosen.colour_name):
        return None

    return old.colour_hex


def _copy_with(
    session: Session, current: Estimate, channels: Sequence[ChannelRequirement]
) -> Estimate:
    """The same estimate with these names, in place of the present one."""
    mismatch = total_conflict(current.total_grams, channels)
    estimate = plates.add_estimate(
        session,
        current.plate_id,
        source=Provenance(current.source),
        channels=channels,
        total_grams=current.total_grams,
        duration_s=current.duration_s,
        grams_include_waste=current.grams_include_waste,
        # ``add_estimate`` adds the mismatch of the total itself.
        conflicts=[one for one in current.conflicts if one != mismatch],
        slice_id=current.slice_id,
    )
    estimate.accepted_at = current.accepted_at or utc_now()
    estimate.stale_reason = current.stale_reason
    estimate.channels = _marked(current.channels, channels)
    session.flush()

    return estimate


def _marked(
    old_data: Sequence[dict[str, Any]], channels: Sequence[ChannelRequirement]
) -> list[dict[str, Any]]:
    """The stored channels, each with the names that the owner entered, now or before."""
    old = {data["channel"]: data for data in old_data}
    marked = []

    for channel in channels:
        data = channel_to_json(channel)
        was = old.get(channel.channel, {})
        entered = set(was.get(_ENTERED, ()))
        entered |= {name for name in _NAMES if data[name] not in (None, was.get(name))}

        if entered:
            data[_ENTERED] = sorted(entered)

        marked.append(data)

    return marked


def _changed_channels(
    old: Sequence[ChannelRequirement], new: Sequence[ChannelRequirement]
) -> list[tuple[ChannelRequirement, ChannelRequirement]]:
    """Before and after of each channel that is different now."""
    before = {one.channel: one for one in old}
    nothing = {one.channel: ChannelRequirement(one.channel, None, None, None, None) for one in new}

    return [
        (before.get(one.channel, nothing[one.channel]), one)
        for one in new
        if one != before.get(one.channel)
    ]


def _record(
    session: Session,
    actor: Actor,
    plate: Plate,
    before: Estimate,
    after: Estimate,
    old: Sequence[ChannelRequirement],
    new: Sequence[ChannelRequirement],
) -> None:
    changed = _changed_channels(old, new)
    materials = [
        (was.material, now.material) for was, now in changed if was.material != now.material
    ]
    colours = [
        (was.colour_name, now.colour_name)
        for was, now in changed
        if (was.colour_name, was.colour_hex) != (now.colour_name, now.colour_hex)
    ]
    words = history_text.filament_named(
        actor,
        history.model_item(session, plate.model_id),
        history.plate_item(plate),
        materials,
        colours,
    )
    history.log(
        session,
        actor,
        "estimate.set",
        words.sentence,
        words.detail,
        target=history.plate_item(plate),
        items=[*words.items, *history.estimate_files(session, [after])],
        changes={"estimate": {"from": str(before.id), "to": str(after.id)}},
        facts={"source": after.source},
        changed_values=[undo_values.plate_estimate(plate.id)],
        can_undo=True,
    )

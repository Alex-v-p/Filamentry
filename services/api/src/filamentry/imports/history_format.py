"""How the history writes estimates and plates. The sentences are in ``history_text``."""

from collections.abc import Collection, Mapping, Sequence
from decimal import Decimal
from string.templatelib import Template
from uuid import UUID

from filamentry.activity.contracts import LinkedItem, Wording
from filamentry.activity.sentences import counted
from filamentry.imports.contracts import ChannelRequirement, PlateContent
from filamentry.imports.models import Estimate
from filamentry.imports.parsing.types import ParsedFile, ParsedPlate
from filamentry.imports.values import channel_from_json, total_conflict, total_of
from filamentry.library.contracts import RevisionRef

NOT_SET = "not set"


def sentence_case(text: str) -> str:
    return text[:1].upper() + text[1:]


# --- Estimates ----------------------------------------------------------------------------------


def grams(value: Decimal) -> str:
    """``15.00 g``: an estimate has two decimals, and a third one only when that is not 0."""
    is_finer = value != round(value, 2)

    return f"{value:,.3f} g" if is_finer else f"{value:,.2f} g"


def duration(seconds: int) -> str:
    """``1 h 30 min``, to the nearest minute."""
    minutes = (seconds + 30) // 60
    hours, rest = divmod(minutes, 60)

    if minutes == 0:
        return "less than 1 min"

    return " ".join([*([f"{hours:,} h"] if hours else []), *([f"{rest} min"] if rest else [])])


def figures(estimate: Estimate | None) -> str:
    """``27.50 g black and 5.00 g white, 1 h 30 min``. What is missing is called unknown."""
    if estimate is None:
        return "unknown"

    channels = [channel_from_json(data) for data in estimate.channels]
    filament = _filament(channels, estimate.total_grams)
    time = "unknown time" if estimate.duration_s is None else duration(estimate.duration_s)

    return f"{filament or 'unknown grams'}, {time}"


def _filament(channels: Sequence[ChannelRequirement], stated_total: Decimal | None) -> str | None:
    known = [(channel, channel.grams) for channel in channels if channel.grams]
    is_complete = all(channel.grams is not None for channel in channels)

    if known and is_complete and total_conflict(stated_total, channels) is None:
        per_channel = [_of_channel(channel, amount) for channel, amount in known]
        *others, last = per_channel

        return f"{', '.join(others)} and {last}" if others else last

    total = total_of(stated_total, channels)

    if total is not None:
        return grams(total)

    if known:
        return f"at least {grams(sum((amount for _, amount in known), Decimal(0)))}"

    return None


def _of_channel(channel: ChannelRequirement, amount: Decimal) -> str:
    # A slicer gives a colour as a code, which says nothing to a reader; the material does.
    filament = channel.colour_name.lower() if channel.colour_name else channel.material

    return f"{grams(amount)} {filament}" if filament else grams(amount)


# --- What a file holds --------------------------------------------------------------------------


def found_in(parsed: ParsedFile) -> str:
    """``2 plates, 32.50 g estimated.``, as in the column "Found" of docs/design/D3.md."""
    if not parsed.plates:
        shapes = len(parsed.objects)

        return "One part, no estimate." if shapes <= 1 else f"{shapes:,} shapes, no estimate."

    totals = [total_of(plate.total_grams, _channels(plate)) for plate in parsed.plates]
    known = [total for total in totals if total is not None]
    number = counted(len(totals), "plate")

    if not known:
        return f"{number}, no estimate."

    if len(known) < len(totals):
        return f"{number}, {len(totals) - len(known):,} without estimate."

    return f"{number}, {grams(sum(known, Decimal(0)))} estimated."


def _channels(plate: ParsedPlate) -> list[ChannelRequirement]:
    return [
        ChannelRequirement(
            channel=channel.channel,
            material=channel.material,
            colour_name=None,
            colour_hex=channel.colour_hex,
            grams=channel.grams,
        )
        for channel in plate.channels
    ]


# --- What a plate prints ------------------------------------------------------------------------


def part_item(ref: RevisionRef) -> LinkedItem:
    # The only part of a simple model goes by the name of the model.
    return LinkedItem("part", ref.part_id, ref.part_name or ref.model_name)


def pieces(
    contents: Collection[PlateContent],
    refs: Mapping[UUID, RevisionRef],
    several_revisions: Collection[UUID] = (),
) -> Wording:
    """``1 × Frame and 2 × Rail``. Nobody knows what is on a plate without contents: "not set".

    ``several_revisions`` are parts of which another revision is mentioned too.
    """
    if not contents:
        return NOT_SET

    # By name, so that both sides of a change have the same order.
    in_order = sorted(
        contents,
        key=lambda content: (
            part_item(refs[content.revision_id]).name or "",
            refs[content.revision_id].revision_label,
        ),
    )

    return (
        t"{[_piece(content, refs[content.revision_id], several_revisions) for content in in_order]}"
    )


def _piece(
    content: PlateContent, ref: RevisionRef, several_revisions: Collection[UUID]
) -> Template:
    piece = t"{content.copies} × {part_item(ref)}"

    return t"{piece} (revision {ref.revision_label})" if ref.part_id in several_revisions else piece


def pieces_changed(
    old: Collection[PlateContent],
    new: Collection[PlateContent],
    refs: Mapping[UUID, RevisionRef],
) -> tuple[Wording, Wording]:
    """Both sides, with the revisions where only those tell them apart."""
    revisions: dict[UUID, set[UUID]] = {}

    for content in (*old, *new):
        part_id = refs[content.revision_id].part_id
        revisions.setdefault(part_id, set()).add(content.revision_id)

    several = {part_id for part_id, found in revisions.items() if len(found) > 1}

    return pieces(old, refs, several), pieces(new, refs, several)

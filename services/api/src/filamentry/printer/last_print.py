"""The last good print of a plate as figures for the next one: E6 of docs/design/D3.md."""

from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.imports import service as imports
from filamentry.imports.contracts import (
    MIN_PRINT_ESTIMATE_S,
    ChannelRequirement,
    LastPrint,
    PlateContent,
    PlateRequirement,
)
from filamentry.library import service as library
from filamentry.printer.contents import contents_of, known_plate, used_channels
from filamentry.printer.contracts import OwnerResult
from filamentry.printer.models import Attempt
from filamentry.printer.print_filaments import is_same_filament
from filamentry.printer.saved_form import as_usage
from filamentry.spools import service as spools
from filamentry.spools.contracts import SpoolStock

_LONG_AGO = datetime.min.replace(tzinfo=UTC)


def follow(session: Session, attempt: Attempt) -> None:
    """Whenever what is known of a print changed, with the models locked. The same print twice
    changes nothing, and one that isn't a good print of this plate any more gives no figures."""
    plate = known_plate(session, attempt.plate_id)
    found = None if plate is None else _figures_of(session, attempt, plate)

    if plate is None or found is None:
        forget(session, attempt)
        return

    # It can have been linked to another plate before.
    imports.forget_last_print(session, attempt.id, keep_plate_id=plate.plate_id)
    imports.record_last_print(session, plate.plate_id, found)


def forget(session: Session, attempt: Attempt) -> None:
    """Its result was taken back. Its own grams may not be the estimate that holds its spools."""
    imports.forget_last_print(session, attempt.id)


def _figures_of(session: Session, attempt: Attempt, plate: PlateRequirement) -> LastPrint | None:
    """Only a Good print with its grams and time known says something."""
    if (
        attempt.owner_result != OwnerResult.GOOD
        or attempt.elapsed_s is None
        or attempt.elapsed_s < MIN_PRINT_ESTIMATE_S
    ):
        return None

    if not attempt.settlement_complete or _is_only_simulated(session, attempt, plate):
        return None

    if _has_newer_good_print(session, attempt):
        return None

    channels = _channels(session, attempt, plate)

    if not channels:
        return None

    contents = tuple(
        PlateContent(row.revision_id, row.copies) for row in contents_of(session, attempt.id)
    )

    return LastPrint(
        attempt_id=attempt.id,
        channels=channels,
        duration_s=attempt.elapsed_s,
        started_at=attempt.started_at,
        contents=contents if attempt.contents_known else None,
    )


def _is_only_simulated(session: Session, attempt: Attempt, plate: PlateRequirement) -> bool:
    """A simulated print says something about a sample model, and nothing about the owner's own."""
    if not attempt.simulated:
        return False

    return not any(one.is_demo for one in library.model_summaries(session, [plate.model_id]))


def _has_newer_good_print(session: Session, attempt: Attempt) -> bool:
    """An older print can be confirmed after a newer one, and then the newer one is the last."""
    others = session.scalars(
        select(Attempt).where(
            Attempt.plate_id == attempt.plate_id,
            Attempt.id != attempt.id,
            Attempt.owner_result == OwnerResult.GOOD,
            (Attempt.elapsed_s >= MIN_PRINT_ESTIMATE_S) | Attempt.elapsed_s.is_(None),
            Attempt.merged_into_id.is_(None),
            Attempt.removed_at.is_(None),
        )
    )
    ended = attempt.ended_by or _LONG_AGO

    return any((one.ended_by or _LONG_AGO) > ended for one in others)


def _channels(
    session: Session, attempt: Attempt, plate: PlateRequirement
) -> tuple[ChannelRequirement, ...]:
    """The grams per filament of the plate. Empty: not all of them are known, or nobody knows
    which filament a spool stood for."""
    # 0 g on an unknown spool says that there was no other spool.
    lines = [
        line
        for line in as_usage(attempt.usage_lines)
        if line.spool_id is not None or line.grams != 0
    ]
    on_plate = used_channels(plate)
    stock = {
        one.spool_id: one
        for one in spools.list_stock(session, [line.spool_id for line in lines if line.spool_id])
    }
    found: dict[int, ChannelRequirement] = {}

    for line in lines:
        spool = stock.get(line.spool_id) if line.spool_id else None
        channel = _filament_of(spool, on_plate)

        if line.grams is None or channel is None:
            return ()

        used = ChannelRequirement(
            channel,
            spool.material if spool else None,
            spool.colour_name if spool else None,
            spool.colour_hex if spool else None,
            line.grams,
        )
        before = found.get(channel)

        if before is not None:
            # The first spool ran out, and another one of the same filament went on.
            if replace(before, grams=None) != replace(used, grams=None):
                return ()

            used = replace(used, grams=line.grams + (before.grams or Decimal(0)))

        found[channel] = used

    return tuple(found[channel] for channel in sorted(found))


def _filament_of(spool: SpoolStock | None, on_plate: Sequence[ChannelRequirement]) -> int | None:
    """The filament of the plate that the spool was used for. A line of the usage names the slot of
    the printer, and that says nothing about the file."""
    if len(on_plate) <= 1:
        return on_plate[0].channel if on_plate else 1

    fitting = [one.channel for one in on_plate if spool and is_same_filament(spool, one)]

    return fitting[0] if len(fitting) == 1 else None

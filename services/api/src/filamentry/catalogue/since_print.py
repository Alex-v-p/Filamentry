""" "Since the print that fit": what is different now (D2, "The file to print").

Only facts that are known on both sides are compared. A print remembers its spools and slots, and
not its file, nozzle or settings: those stay unknown until it does.
"""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.catalogue.schemas_model import PageRevision
from filamentry.catalogue.schemas_print_again import (
    SinceFact,
    SinceRow,
    SinceState,
    SinceThePrint,
)
from filamentry.imports.schemas_model_page import FileToPrint
from filamentry.library.schemas import PrintOut
from filamentry.planner.print_check import CheckedLine
from filamentry.printer import service as printer
from filamentry.spools import service as spools

_ORDER = list(SinceState)


def since_the_print(
    session: Session,
    revision: PageRevision,
    last_print: PrintOut | None,
    files: Sequence[FileToPrint],
    lines: Sequence[CheckedLine],
) -> SinceThePrint | None:
    """None: there is no good print to compare with."""
    fit = revision.fit if revision.status == "fits" else None
    fitted_id = fit.attempt_id if fit else None

    if fitted_id is None and last_print is None:
        return None

    is_last = last_print is not None and fitted_id in (None, last_print.attempt_id)
    before = last_print if is_last else None
    attempt_id = fitted_id or (before.attempt_id if before else None)
    finished_at = before.finished_at if before else None
    facts = [
        # Both are of the revision that is shown: a print of another one isn't looked at.
        SinceFact(
            row=SinceRow.REVISION,
            state=SinceState.SAME,
            before=revision.label,
            now=revision.label,
        ),
        *_file(files, before),
        *_filament(session, attempt_id, before, lines),
    ]

    return SinceThePrint(
        attempt_id=attempt_id,
        is_print_that_fit=fitted_id is not None,
        finished_at=finished_at,
        facts=sorted(facts, key=lambda one: _ORDER.index(one.state)),
    )


def _file(files: Sequence[FileToPrint], before: PrintOut | None) -> list[SinceFact]:
    if not files:
        return []

    names = ", ".join(one.name for one in files)
    ended_at = before.finished_at if before else None
    # Added after that print, so it can't have been printed from it.
    is_new = ended_at is not None and all(one.added_at > ended_at for one in files)
    nozzles = {one.nozzle_mm for one in files}

    return [
        SinceFact(
            row=SinceRow.FILE, state=SinceState.NEW if is_new else SinceState.UNKNOWN, now=names
        ),
        SinceFact(
            row=SinceRow.NOZZLE,
            state=SinceState.UNKNOWN,
            now=next(iter(nozzles)) if len(nozzles) == 1 else None,
        ),
        SinceFact(row=SinceRow.SETTINGS, state=SinceState.UNKNOWN),
    ]


def _filament(
    session: Session,
    attempt_id: UUID | None,
    before: PrintOut | None,
    lines: Sequence[CheckedLine],
) -> list[SinceFact]:
    used = spools.spools_of_print(session, attempt_id) if attempt_id else ()
    used_ids = {one.spool_id for one in used}
    stock = (
        spools.list_stock(session, [one for one in used_ids if one is not None])
        if used_ids - {None}
        else []
    )
    chosen = {one.spool.spool_id: one for line in lines for one in line.spools}
    is_known = bool(used_ids) and None not in used_ids
    materials = {one.material for one in stock if one.material is not None} if is_known else set()
    if any(one.material is None for one in stock):
        materials.clear()

    if not stock and before is not None and before.material:
        materials = {before.material}

    slots = {one.channel for one in used if one.channel is not None} if is_known else set()

    current = {one.material for one in chosen.values() if one.material is not None}
    if any(one.material is None for one in chosen.values()):
        current.clear()

    return [
        _compared(SinceRow.MATERIAL, materials, current),
        _compared(
            SinceRow.SPOOL,
            {one.label for one in stock} if is_known else set(),
            {one.spool.label for one in chosen.values()},
        ),
        _compared(
            SinceRow.SLOT,
            {str(one) for one in slots},
            _slots_now(session, set(chosen)),
        ),
    ]


def _slots_now(session: Session, spool_ids: set[UUID]) -> set[str]:
    source = printer.source_state(session)
    places = spools.slot_states(session, source.slots_id, source.channels).slots
    found = {one.spool_id: one.channel for one in places if one.spool_id in spool_ids}

    # One that isn't loaded has no slot yet, so there is nothing to compare.
    if not spool_ids or found.keys() != spool_ids or None in found.values():
        return set()

    return {str(channel) for channel in found.values()}


def _compared(row: SinceRow, before: set[str], now: set[str]) -> SinceFact:
    if not before or not now:
        state = SinceState.UNKNOWN
    else:
        is_same = {one.casefold() for one in before} == {one.casefold() for one in now}
        state = SinceState.SAME if is_same else SinceState.CHANGED

    return SinceFact(
        row=row,
        state=state,
        before=", ".join(sorted(before)) or None,
        now=", ".join(sorted(now)) or None,
    )

"""What the owner sets on a plate itself: copies, colour, material, printer and nozzle (E11)."""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import replace
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.core.clock import local_timezone, utc_now
from filamentry.core.errors import InvalidInputError, NotFoundError
from filamentry.imports import figure_history, figure_store
from filamentry.imports.contracts import PlateChange
from filamentry.imports.figure_catch_up import catch_up
from filamentry.imports.figure_events import as_filaments
from filamentry.imports.figure_facts import moment_at
from filamentry.imports.figures.compare import compare
from filamentry.imports.figures.events import PlateChanged
from filamentry.imports.figures.facts import PlateFacts, PlateFilament
from filamentry.imports.figures.fold import apply
from filamentry.imports.figures.plate_state import PlateState
from filamentry.imports.figures.state import has_become_old
from filamentry.imports.history_text import SettingChange
from filamentry.imports.models import Plate, Slice
from filamentry.library import service as library


def change_plate(session: Session, actor: Actor, plate_id: UUID, change: PlateChange) -> None:
    """What is changed here lies on top of the project until the whole project comes again."""
    plate = session.get(Plate, plate_id)

    if plate is None or plate.archived_at is not None:
        raise NotFoundError("This plate does not exist.")

    state = catch_up(session, [plate_id])[plate_id]
    event = plate_changed(session, change)

    # Two entries in the history, so each is an act with an undo of its own.
    state = _change_settings(session, actor, plate, state, replace(event, copies={}), change)
    _change_copies(session, actor, plate, state, PlateChanged(event.at, copies=event.copies))


def plate_changed(session: Session, change: PlateChange) -> PlateChanged:
    settings = {}

    if change.printer_model is not None:
        settings["printer"] = change.printer_model.strip().casefold()

    if change.nozzle_mm is not None:
        settings["nozzle"] = f"{change.nozzle_mm.normalize():f}"

    if any(one.copies < 1 for one in change.copies):
        raise InvalidInputError("A plate prints at least one copy of each part.")

    refs = library.revision_refs(session, [one.revision_id for one in change.copies])

    if len(refs) != len({one.revision_id for one in change.copies}):
        raise NotFoundError("One of these part revisions does not exist.")

    return PlateChanged(
        at=moment_at(utc_now(), local_timezone()),
        filaments=as_filaments(change.filaments),
        settings=settings,
        copies={str(refs[one.revision_id].part_id): one.copies for one in change.copies},
    )


def _is_another_plate(changed: PlateState, before: PlateState) -> bool:
    """By the values that the rule compares. The words of the history leave some of them out."""
    if changed.contents != before.contents:
        return True

    found = compare(changed.now().facts, before.now().facts)

    return bool(found.differences or found.missing_on_one_side)


# --- Settings -------------------------------------------------------------------------------------


def _change_settings(
    session: Session,
    actor: Actor,
    plate: Plate,
    before: PlateState,
    event: PlateChanged,
    change: PlateChange,
) -> PlateState:
    if not _is_another_plate(apply(before, event, 0), before):
        return before

    task = figure_store.new_task()
    after = figure_store.append(session, actor, plate.id, [event], task)
    plate.updated_at = utc_now()
    printers = _printer_names(session, plate, change.printer_model)
    changes = _setting_changes(before.now().facts, after.now().facts, printers)
    figure_history.record_plate_settings(
        session, actor, plate, changes, task, is_old_now=_estimate_became_old(before, after)
    )

    return after


def _estimate_became_old(before: PlateState, after: PlateState) -> bool:
    """Other figures can take over that do count, and then the estimate of the plate isn't old."""
    in_use_before = before.in_use()
    in_use_after = after.in_use()

    if in_use_before is None or in_use_after is None:
        return False

    return has_become_old(
        before.verdict(in_use_before.figures.id).state,
        after.verdict(in_use_after.figures.id).state,
    )


def _printer_names(session: Session, plate: Plate, chosen: str | None) -> dict[str, str]:
    """As they are written. The rule compares them without capitals."""
    in_files = session.scalars(
        select(Slice.printer_model)
        .join(Plate, Plate.id == Slice.plate_id)
        .where(Plate.model_id == plate.model_id, Slice.printer_model.is_not(None))
        .order_by(Slice.id)
    )
    names = [*(one for one in in_files if one), *([chosen] if chosen else [])]

    return {name.strip().casefold(): name.strip() for name in names}


def _setting_changes(
    before: PlateFacts, after: PlateFacts, printers: Mapping[str, str]
) -> list[SettingChange]:
    """In the order of D9: colour, material, printer, nozzle."""
    old_filaments, new_filaments = _filaments_that_differ(before, after)
    colours = [_joined([one.colour for one in side]) for side in (old_filaments, new_filaments)]
    materials = [_joined([one.material for one in side]) for side in (old_filaments, new_filaments)]
    old_printer, new_printer = (one.settings.get("printer") for one in (before, after))
    old_nozzle, new_nozzle = (one.settings.get("nozzle") for one in (before, after))
    changes = [
        SettingChange("colour", *(one.lower() if one else None for one in colours)),
        SettingChange("material", *materials),
        SettingChange(
            "printer",
            *(printers.get(one, one) if one else None for one in (old_printer, new_printer)),
        ),
        SettingChange(
            "nozzle", *(f"{one} mm" if one else None for one in (old_nozzle, new_nozzle))
        ),
    ]
    changed = [one for one in changes if one.old != one.new]

    # Only which filaments are surely used was said, so the colours read the same.
    return changed or [changes[0]]


def _filaments_that_differ(
    before: PlateFacts, after: PlateFacts
) -> tuple[Sequence[PlateFilament], Sequence[PlateFilament]]:
    old, new = ([one for one in side.filaments or () if one.is_used] for side in (before, after))

    if len(old) != len(new):
        return old, new

    pairs = [
        (one, other)
        for one, other in zip(old, new, strict=True)
        if (one.colour, one.material) != (other.colour, other.material)
    ]

    return ([one for one, _ in pairs], [other for _, other in pairs]) if pairs else (old, new)


def _joined(names: Sequence[str | None]) -> str | None:
    """``Black and white``. None: not one of them is known."""
    return " and ".join(one or "unknown" for one in names) if any(names) else None


# --- Copies ---------------------------------------------------------------------------------------


def _change_copies(
    session: Session, actor: Actor, plate: Plate, before: PlateState, event: PlateChanged
) -> None:
    if not _is_another_plate(apply(before, event, 0), before):
        return

    task = figure_store.new_task()
    after = figure_store.append(session, actor, plate.id, [event], task)
    plate.updated_at = utc_now()
    names = _part_names(session, before)
    old, new = (_copies_in_words(one.now().facts, names) for one in (before, after))
    figure_history.record_plate_copies(session, actor, plate, old, new, task)


def _part_names(session: Session, state: PlateState) -> dict[str, str]:
    revision_ids = [UUID(one.revision) for one in state.contents if one.revision]
    refs = library.revision_refs(session, revision_ids)

    return {str(ref.part_id): ref.part_name or ref.model_name for ref in refs.values()}


def _copies_in_words(facts: PlateFacts, names: Mapping[str, str]) -> str:
    """``2 copies``, or per part when there are several: ``2 × Frame and 3 × Rail``."""
    copies: Counter[str] = Counter()

    for one in facts.objects or ():
        copies[names.get(one.part or "", "other shape")] += one.copies

    if len(copies) > 1:
        return " and ".join(f"{number} × {name}" for name, number in sorted(copies.items()))

    number = copies.total()

    return f"{number} {'copy' if number == 1 else 'copies'}" if number else "unknown"

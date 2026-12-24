"""What a model is printed in: which materials and colours its needed parts take."""

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from filamentry.core.colours import colour_name
from filamentry.library.contracts import Filament, PartKind
from filamentry.library.models import Model, ModelFilament, Part, PrintRecord


def named(filament: Filament) -> Filament:
    """The same with a name for its colour, because colours are compared by name (D1)."""
    return Filament(
        material=(filament.material or "").strip() or None,
        colour_name=colour_name(filament.colour_name, filament.colour_hex),
        colour_hex=filament.colour_hex,
    )


def to_json(filament: Filament) -> dict[str, Any]:
    return {
        "material": filament.material,
        "colour_name": filament.colour_name,
        "colour_hex": filament.colour_hex,
    }


def needed_filaments(
    session: Session, model_ids: Sequence[UUID]
) -> Mapping[UUID, tuple[Filament, ...]]:
    """Per model each material and colour once, in slicer order. Empty: unknown.

    What the owner set on a part goes before the slicer files, which don't say which part it is
    about. They only count for a model as long as he hasn't set every needed part.

    ASSUMPTION(filament-from-prints): with neither, what the model was printed in counts, so that a
    model from before the app is not "Unknown" while its prints say it is black PETG.
    """
    by_model: dict[UUID, tuple[Filament, ...]] = defaultdict(tuple)
    set_on_parts: dict[UUID, list[list[dict[str, Any]] | None]] = defaultdict(list)
    from_files: dict[UUID, list[Filament]] = defaultdict(list)

    for model_id, filaments in session.execute(
        select(Part.model_id, Part.filaments)
        .where(
            Part.model_id.in_(model_ids),
            Part.archived_at.is_(None),
            Part.kind == PartKind.NEEDED,
        )
        .order_by(Part.position, Part.id)
    ):
        set_on_parts[model_id].append(filaments)

    for row in session.scalars(
        select(ModelFilament)
        .where(ModelFilament.model_id.in_(model_ids))
        .order_by(ModelFilament.model_id, ModelFilament.position)
    ):
        from_files[row.model_id].append(Filament(row.material, row.colour_name, row.colour_hex))

    for model_id in model_ids:
        parts = set_on_parts[model_id]
        found = [Filament(**values) for one in parts if one for values in one]

        if not parts or None in parts:
            found += from_files[model_id]

        by_model[model_id] = _each_once(found)

    unknown = [model_id for model_id in model_ids if not by_model[model_id]]

    return by_model | _from_prints(session, unknown)


def _each_once(filaments: Iterable[Filament]) -> tuple[Filament, ...]:
    by_name: dict[tuple[str, str], Filament] = {}

    for filament in filaments:
        key = ((filament.material or "").casefold(), (filament.colour_name or "").casefold())
        by_name.setdefault(key, filament)

    return tuple(by_name.values())


def _from_prints(session: Session, model_ids: Sequence[UUID]) -> dict[UUID, tuple[Filament, ...]]:
    """What each model was printed in, the newest print first."""
    printed: dict[UUID, list[Filament]] = {model_id: [] for model_id in model_ids}

    if not model_ids:
        return {}

    rows = session.execute(
        select(PrintRecord.model_id, PrintRecord.material, PrintRecord.colour_name)
        .join(Model, Model.id == PrintRecord.model_id)
        .where(
            PrintRecord.model_id.in_(model_ids),
            or_(Model.is_demo, PrintRecord.simulated.is_(False)),
            or_(PrintRecord.material.is_not(None), PrintRecord.colour_name.is_not(None)),
        )
        .order_by(PrintRecord.finished_at.desc().nulls_last(), PrintRecord.id.desc())
    )

    for model_id, material, colour in rows:
        printed[model_id].append(Filament(material, colour))

    return {model_id: _each_once(found) for model_id, found in printed.items()}

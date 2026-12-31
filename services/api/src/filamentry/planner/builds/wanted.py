"""Which parts a project wants, and which plates print them."""

from collections.abc import Collection, Iterable, Mapping, Sequence
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.imports.contracts import PlateRequirement
from filamentry.library import service as library
from filamentry.library.contracts import PartKind
from filamentry.planner.engine.parts import PartCopies, PartNeed, PlateOffer, choose_plates
from filamentry.planner.models import ProjectPartRow


def parts_on(session: Session, plates: Iterable[PlateRequirement]) -> dict[UUID, set[UUID]]:
    """Per plate the parts that are known to be on it."""
    of_plates = list(plates)
    revision_ids = {one.revision_id for plate in of_plates for one in plate.contents}
    refs = library.revision_refs(session, sorted(revision_ids))

    return {
        plate.plate_id: {
            refs[one.revision_id].part_id for one in plate.contents if one.revision_id in refs
        }
        for plate in of_plates
    }


def pieces_wanted(part: ProjectPartRow, sets: int) -> int:
    """A test print is printed once, however many models are made."""
    return part.needed * (1 if part.kind == PartKind.TEST else sets)


def plates_for_parts(
    session: Session,
    parts: Sequence[ProjectPartRow],
    plates: Sequence[PlateRequirement],
    sets: int,
) -> dict[UUID, int]:
    """How often each plate is printed so that every included part gets its pieces.

    By part and not by revision: a plate prints the revision in use of each part.
    """
    refs = library.revision_refs(
        session, sorted({one.revision_id for plate in plates for one in plate.contents})
    )
    needs = [
        PartNeed(str(part.part_id), pieces_wanted(part, sets), PartKind(part.kind))
        for part in parts
        if part.is_included
    ]
    return select_copies(needs, plates, {key: ref.part_id for key, ref in refs.items()})


def select_copies(
    needs: Sequence[PartNeed],
    plates: Sequence[PlateRequirement],
    part_ids: Mapping[UUID, UUID],
) -> dict[UUID, int]:
    """The picker can supply the same revision lookup in one batch across models."""
    # Plates that take equally long are chosen by their ID, so the lowest number goes first.
    in_order = sorted(plates, key=number_key)
    name_of = {plate.plate_id: f"{place:04}" for place, plate in enumerate(in_order)}
    offers = [
        PlateOffer(
            plate_id=name_of[plate.plate_id],
            contents=tuple(
                PartCopies(str(part_ids[one.revision_id]), one.copies)
                for one in plate.contents
                if one.revision_id in part_ids
            ),
            duration_s=plate.duration_s,
            contents_known=plate.contents_known,
        )
        for plate in in_order
    ]
    chosen = {one.plate_id: one.runs for one in choose_plates(needs, offers).runs}

    return {
        plate.plate_id: chosen[name_of[plate.plate_id]]
        for plate in in_order
        if name_of[plate.plate_id] in chosen
    }


def is_optional_plate(part_ids: Collection[UUID], kinds: Mapping[UUID, str]) -> bool:
    """It holds optional parts only. When nobody knows what is on it, it is needed."""
    return bool(part_ids) and all(kinds.get(one) == PartKind.OPTIONAL for one in part_ids)


def is_test_plate(part_ids: Collection[UUID], kinds: Mapping[UUID, str]) -> bool:
    return bool(part_ids) and all(kinds.get(one) == PartKind.TEST for one in part_ids)


def number_key(plate: PlateRequirement) -> tuple[int, str, str]:
    number = plate.slicer_plate_id

    return (int(number) if number.isdigit() else 10**9, number, str(plate.plate_id))

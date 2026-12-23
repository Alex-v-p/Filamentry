"""What the owner enters by hand: plates without a file, their contents and estimates."""

from collections.abc import Sequence
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import ActivityEvent, Actor
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, InvalidInputError, NotFoundError
from filamentry.core.ids import new_id
from filamentry.core.signals import Provenance
from filamentry.imports import plates
from filamentry.imports.contracts import ChannelRequirement, NewPlate, PlateContent
from filamentry.imports.models import Estimate, Plate
from filamentry.library import service as library

# The column is a 32-bit integer.
MAX_DURATION_S = 2**31 - 1


def load_plate(session: Session, plate_id: UUID) -> Plate:
    plate = session.get(Plate, plate_id)

    if plate is None or plate.archived_at is not None:
        raise NotFoundError("This plate does not exist.")

    return plate


def _check_contents(session: Session, contents: Sequence[PlateContent]) -> None:
    if any(content.copies < 1 for content in contents):
        raise InvalidInputError("A plate prints at least one copy of each listed part.")

    if any(
        content.channels is not None and any(channel < 1 for channel in content.channels)
        for content in contents
    ):
        raise InvalidInputError("Material channels are numbered from 1.")

    known = library.revision_refs(session, [content.revision_id for content in contents])

    if any(content.revision_id not in known for content in contents):
        raise NotFoundError("One of these part revisions does not exist.")


def _check_figures(
    channels: Sequence[ChannelRequirement], total_grams: Decimal | None, duration_s: int | None
) -> None:
    grams = [total_grams, *(channel.grams for channel in channels)]

    if any(value is not None and value < 0 for value in grams):
        raise InvalidInputError("Grams cannot be negative.")

    if duration_s is not None and duration_s <= 0:
        raise InvalidInputError("Leave the print time empty when you do not know it.")

    if duration_s is not None and duration_s > MAX_DURATION_S:
        raise InvalidInputError("This print time is too long.")


def create_plate(session: Session, actor: Actor, new: NewPlate) -> UUID:
    """Adds a plate without a file. A repeat with the same source key changes nothing."""
    if new.source_key is not None:
        existing = session.scalar(select(Plate.id).where(Plate.source_key == new.source_key))

        if existing is not None:
            return existing

    _check_contents(session, new.contents)
    _check_figures(new.channels, new.total_grams, new.duration_s)

    if not library.parts_of(session, new.model_id):
        raise NotFoundError("This model does not exist.")

    position = plates.next_position(session, new.model_id)
    plate_id: UUID | None = session.scalar(
        insert(Plate)
        .values(
            id=new_id(),
            project_id=None,
            model_id=new.model_id,
            slicer_plate_id=new.slicer_plate_id or str(position + 1),
            position=position,
            name=new.name,
            source_key=new.source_key,
            objects={},
            unassigned_objects=[],
            version=1,
            created_at=utc_now(),
            updated_at=utc_now(),
        )
        .on_conflict_do_nothing(index_elements=[Plate.source_key])
        .returning(Plate.id)
    )

    # Someone else created it between the check and the insert.
    if plate_id is None:
        by_key = select(Plate.id).where(Plate.source_key == new.source_key)
        winner: UUID = session.scalars(by_key).one()

        return winner

    plates.set_contents(session, plate_id, new.contents)

    if new.channels or new.total_grams is not None or new.duration_s is not None:
        plates.add_estimate(
            session,
            plate_id,
            source=new.provenance,
            channels=new.channels,
            total_grams=new.total_grams,
            duration_s=new.duration_s,
        )

    _record_plate(session, actor, "plate.added", plate_id, new.name, f"Added plate “{new.name}”")

    return plate_id


def set_plate_contents(
    session: Session,
    actor: Actor,
    plate_id: UUID,
    version: int,
    contents: Sequence[PlateContent],
) -> None:
    """For plates entered by hand. A file says itself what is on its plates."""
    plate = load_plate(session, plate_id)

    if plate.project_id is not None:
        raise ConflictError("This plate comes from a file, which decides what is on it.")

    wanted = sorted(contents, key=lambda content: content.revision_id)

    if wanted == plates.contents_of(session, plate_id):
        return

    plate.check_version(version)
    _check_contents(session, contents)
    plates.set_contents(session, plate_id, contents)
    plates.mark_stale(session, plate_id, "What the plate prints changed.")
    # The contents are rows of their own, so the plate is touched to move its version.
    plate.updated_at = utc_now()
    _record_plate(
        session,
        actor,
        "plate.contents_changed",
        plate_id,
        plate.name,
        f"Changed what plate “{plate.name}” prints",
    )


def set_manual_estimate(
    session: Session,
    actor: Actor,
    plate_id: UUID,
    *,
    channels: Sequence[ChannelRequirement],
    total_grams: Decimal | None,
    duration_s: int | None,
) -> UUID:
    """Stands beside the slicer's estimate and becomes the current one."""
    plate = load_plate(session, plate_id)
    _check_figures(channels, total_grams, duration_s)

    if total_grams is None and duration_s is None and all(c.grams is None for c in channels):
        raise InvalidInputError("Enter the grams or the print time.")

    estimate = plates.add_estimate(
        session,
        plate_id,
        source=Provenance.MANUAL,
        channels=channels,
        total_grams=total_grams,
        duration_s=duration_s,
    )
    _record_plate(
        session,
        actor,
        "estimate.set",
        plate_id,
        plate.name,
        f"Entered an estimate for plate “{plate.name}”",
    )

    return estimate.id


def accept_estimate(session: Session, actor: Actor, estimate_id: UUID) -> UUID:
    """Makes this estimate the current one. Returns its plate."""
    estimate = session.get(Estimate, estimate_id, with_for_update=True)

    if estimate is None:
        raise NotFoundError("This estimate does not exist.")

    plate = load_plate(session, estimate.plate_id)

    if estimate.superseded_by_id is not None:
        raise ConflictError("A newer estimate replaced this one.")

    current = plates.current_estimate(session, plate.id)

    if current is not None and current.id == estimate.id:
        return plate.id

    estimate.accepted_at = utc_now()
    _record_plate(
        session,
        actor,
        "estimate.accepted",
        plate.id,
        plate.name,
        f"Chose the {estimate.source} estimate for plate “{plate.name}”",
    )

    return plate.id


def _record_plate(
    session: Session, actor: Actor, action: str, plate_id: UUID, label: str, summary: str
) -> None:
    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action=action,
            target_type="plate",
            target_id=plate_id,
            target_label=label,
            summary=summary,
        ),
    )

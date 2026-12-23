"""What the owner enters by hand: plates without a file, their contents and estimates."""

from collections.abc import Sequence
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor, LinkedItem
from filamentry.activity.sentences import change
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, InvalidInputError, NotFoundError
from filamentry.core.ids import new_id
from filamentry.core.signals import Provenance
from filamentry.imports import history, history_changes, history_text, plates, undo_values
from filamentry.imports.contracts import ChannelRequirement, NewPlate, PlateContent
from filamentry.imports.history_format import figures, part_item, pieces, sentence_case
from filamentry.imports.history_text import PlateChange, Words
from filamentry.imports.models import Estimate, Plate
from filamentry.imports.values import channel_to_json
from filamentry.library import service as library

# The column is a 32-bit integer.
MAX_DURATION_S = 2**31 - 1


def load_plate(session: Session, plate_id: UUID, *, lock: bool = False) -> Plate:
    if lock:
        # Unsaved changes first: the locked read replaces what the session holds.
        session.flush()

    plate = session.get(Plate, plate_id, with_for_update=lock)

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
    estimate = None

    if new.channels or new.total_grams is not None or new.duration_s is not None:
        estimate = plates.add_estimate(
            session,
            plate_id,
            source=new.provenance,
            channels=new.channels,
            total_grams=new.total_grams,
            duration_s=new.duration_s,
        )

    _record_added(session, actor, session.get_one(Plate, plate_id), estimate)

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

    before = plates.contents_of(session, plate_id)
    wanted = plates.merged_contents(contents)

    if wanted == before:
        return

    plate.check_version(version)
    _check_contents(session, contents)
    plates.set_contents(session, plate_id, wanted)
    plates.mark_stale(session, plate_id, "What the plate prints changed.")
    # The contents are rows of their own, so the plate is touched to move its version.
    plate.updated_at = utc_now()
    _record_contents(session, actor, plate, before, wanted)


def set_manual_estimate(
    session: Session,
    actor: Actor,
    plate_id: UUID,
    *,
    channels: Sequence[ChannelRequirement],
    total_grams: Decimal | None,
    duration_s: int | None,
) -> UUID:
    """Stands beside the slicer's estimate and becomes the current one.

    Figures that already count change nothing. When those were outdated, this confirms them.
    """
    # Locked, so that of two equal requests at once the second one sees the first.
    plate = load_plate(session, plate_id, lock=True)
    _check_figures(channels, total_grams, duration_s)

    if total_grams is None and duration_s is None and all(c.grams is None for c in channels):
        raise InvalidInputError("Enter the grams or the print time.")

    before = plates.current_estimate(session, plate_id)
    is_same = (
        before is not None
        and before.source == Provenance.MANUAL
        and before.channels == [channel_to_json(channel) for channel in channels]
        and (before.total_grams, before.duration_s) == (total_grams, duration_s)
    )

    if before is not None and is_same and before.stale_reason is None:
        return before.id

    estimate = plates.add_estimate(
        session,
        plate_id,
        source=Provenance.MANUAL,
        channels=channels,
        total_grams=total_grams,
        duration_s=duration_s,
    )
    model = history.model_item(session, plate.model_id)

    if is_same:
        words = history_text.estimate_confirmed(
            actor, model, history.plate_item(plate), f"{sentence_case(figures(estimate))}."
        )
    else:
        words = history_text.estimate_entered(
            actor, model, _figures_changed(plate, before, estimate)
        )

    _record_estimate(session, actor, "estimate.set", words, plate, before, estimate)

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
    words = history_text.estimate_chosen(
        actor,
        history.model_item(session, plate.model_id),
        _figures_changed(plate, current, estimate),
        Provenance(estimate.source),
    )
    _record_estimate(session, actor, "estimate.accepted", words, plate, current, estimate)

    return plate.id


# --- History ------------------------------------------------------------------------------------


def _part_items(session: Session, contents: Sequence[PlateContent]) -> list[LinkedItem]:
    refs = library.revision_refs(session, [content.revision_id for content in contents])

    return list({ref.part_id: part_item(ref) for ref in refs.values()}.values())


def _record_added(session: Session, actor: Actor, plate: Plate, estimate: Estimate | None) -> None:
    contents = plates.contents_of(session, plate.id)
    refs = library.revision_refs(session, [content.revision_id for content in contents])
    words = history_text.plate_added(
        actor,
        history.model_item(session, plate.model_id),
        history.plate_item(plate),
        pieces(contents, refs),
        None if estimate is None else figures(estimate),
    )
    history.log(
        session,
        actor,
        "plate.added",
        words.sentence,
        words.detail,
        target=history.plate_item(plate),
        items=[*words.items, *_part_items(session, contents)],
        changes={
            "name": change(None, plate.name),
            "contents": change(None, history_changes.contents_as_json(contents)),
            "estimate": change(None, str(estimate.id) if estimate else None),
        },
        changed_values=[
            undo_values.plate_contents(plate.id),
            undo_values.plate_estimate(plate.id),
        ],
        can_undo=True,
        undo_also_needs=[undo_values.plate_unused(plate.id)],
    )


def _record_contents(
    session: Session,
    actor: Actor,
    plate: Plate,
    before: Sequence[PlateContent],
    after: Sequence[PlateContent],
) -> None:
    item = history.plate_item(plate)
    words = history_text.plate_contents_changed(
        actor,
        history.model_item(session, plate.model_id),
        history_changes.contents_in_words(session, [(item, before, after)]),
    )
    history.log(
        session,
        actor,
        "plate.contents_changed",
        words.sentence,
        words.detail,
        target=item,
        items=[*words.items, *_part_items(session, [*before, *after])],
        changes={
            "contents": change(
                history_changes.contents_as_json(before), history_changes.contents_as_json(after)
            )
        },
        changed_values=[undo_values.plate_contents(plate.id)],
        can_undo=True,
    )


def _figures_changed(plate: Plate, before: Estimate | None, after: Estimate) -> PlateChange:
    return PlateChange(history.plate_item(plate), figures(before), figures(after))


def _record_estimate(
    session: Session,
    actor: Actor,
    action: str,
    words: Words,
    plate: Plate,
    before: Estimate | None,
    after: Estimate,
) -> None:
    history.log(
        session,
        actor,
        action,
        words.sentence,
        words.detail,
        target=history.plate_item(plate),
        items=[*words.items, *history.estimate_files(session, [before, after])],
        changes={"estimate": change(str(before.id) if before else None, str(after.id))},
        facts={"source": after.source},
        changed_values=[undo_values.plate_estimate(plate.id)],
        can_undo=True,
    )

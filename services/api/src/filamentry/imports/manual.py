"""What the owner enters by hand: plates without a file, their contents and estimates."""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import replace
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
from filamentry.imports import (
    figure_answers,
    figure_catch_up,
    figure_events,
    figure_history,
    figure_store,
    history,
    history_changes,
    history_text,
    plates,
    undo_values,
)
from filamentry.imports.contracts import (
    ChannelRequirement,
    EstimateState,
    FilamentChoice,
    NewPlate,
    PlateContent,
)
from filamentry.imports.estimate_state import judge_plates
from filamentry.imports.figure_catch_up import present_states
from filamentry.imports.history_format import figures, part_item, pieces, sentence_case
from filamentry.imports.history_text import PlateChange, Words
from filamentry.imports.models import Estimate, Plate
from filamentry.imports.values import channel_from_json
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

    # The undo of a file that is being added must not take this plate for one of that file.
    library.lock_models_of_prints(session, model_ids=[new.model_id])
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
    plate = session.get_one(Plate, plate_id)
    task = figure_store.new_task()
    figure_catch_up.catch_up(session, [plate_id])
    estimate = None

    if new.channels or new.total_grams is not None or new.duration_s is not None:
        estimate = figure_events.type_figures(
            session,
            actor,
            plate,
            task,
            channels=new.channels,
            total_grams=new.total_grams,
            duration_s=new.duration_s,
            provenance=new.provenance,
        )

    _record_added(session, actor, plate, estimate)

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
    # A plate prints the revision in use of each part (D3, E9), also when an older one was named.
    wanted = plates.merged_contents(_with_revisions_in_use(session, contents))

    if wanted == before:
        return

    plate.check_version(version)
    _check_contents(session, contents)
    figure_events.change_contents(session, actor, plate, wanted)
    # The contents are rows of their own, so the plate is touched to move its version.
    plate.updated_at = utc_now()
    _record_contents(session, actor, plate, before, wanted)


def _with_revisions_in_use(
    session: Session, contents: Sequence[PlateContent]
) -> list[PlateContent]:
    refs = library.revision_refs(session, [content.revision_id for content in contents])
    parts = library.parts_of_models(session, {ref.model_id for ref in refs.values()})
    in_use = {
        part.part_id: part.best_revision.revision_id
        for of_model in parts.values()
        for part in of_model
        if part.best_revision is not None
    }

    return [
        replace(
            content, revision_id=in_use.get(refs[content.revision_id].part_id, content.revision_id)
        )
        if content.revision_id in refs
        else content
        for content in contents
    ]


def merge_channels(
    saved: Sequence[ChannelRequirement],
    supplied: Sequence[ChannelRequirement],
    fields: Mapping[int, set[str]],
) -> list[ChannelRequirement]:
    """Merge by channel identity, keeping omitted values distinct from an explicit clear."""
    merged = {line.channel: line for line in saved}
    if len({line.channel for line in supplied}) != len(supplied):
        raise InvalidInputError("Enter each colour once.")

    for line in supplied:
        old = merged.get(line.channel)
        if old is None:
            merged[line.channel] = line
            continue

        changes = {
            key: getattr(line, key)
            for key in ("material", "colour_name", "colour_hex", "grams")
            if key in fields.get(line.channel, set())
        }
        merged[line.channel] = replace(old, **changes)

    return list(merged.values())


def set_manual_estimate(
    session: Session,
    actor: Actor,
    plate_id: UUID,
    *,
    channels: Sequence[ChannelRequirement],
    total_grams: Decimal | None,
    duration_s: int | None,
    not_used: Collection[int] = (),
    for_filaments: Sequence[FilamentChoice] | None = None,
    grams_include_waste: bool | None = None,
    patch: bool | None = None,
    supplied: set[str] | None = None,
    channel_fields: Mapping[int, set[str]] | None = None,
) -> UUID:
    """Becomes the estimate in use, made for the plate as it is now. The one before stays.

    Figures that already count change nothing. When those didn't count any more, this confirms them.
    ``not_used``: channels that the owner left out, which is not the same as unknown.
    ``for_filaments``: they are for another filament than the plate has.
    ``grams_include_waste``: the answer about filament flushed between colours.
    """
    # Locked, so that of two equal requests at once the second one sees the first.
    plate = load_plate(session, plate_id, lock=True)
    states = present_states(session, [plate_id])
    judged = judge_plates(session, [plate_id], states).get(plate_id)
    before = judged.estimate if judged else None

    # Older callers have no field mask. A time on its own can amend the owner's
    # current figures for this plate without borrowing grams from a file or print.
    # Explicit replacement and edits for another filament keep their own meaning.
    if (
        patch is None
        and duration_s is not None
        and total_grams is None
        and not channels
        and not not_used
        and for_filaments is None
        and grams_include_waste is None
        and judged is not None
        and judged.state in (EstimateState.CURRENT, EstimateState.INCOMPLETE)
        and before is not None
        and before.source == Provenance.MANUAL
        and before.for_filaments is None
        and not before.conflicts
    ):
        patch = True
        supplied = {"duration_s"}
        channel_fields = {}

    if patch:
        if supplied is None or channel_fields is None:
            raise InvalidInputError("Say which figures changed.")

        # A patch can complete the current slice, never promote a superseded one.
        if before is not None and for_filaments is None:
            if (
                judged is None
                or judged.state not in (EstimateState.CURRENT, EstimateState.INCOMPLETE)
                or before.conflicts
                or before.for_filaments is not None
            ):
                raise ConflictError("Check the changed slice before editing its figures.")

            channels = merge_channels(
                [channel_from_json(one) for one in before.channels], channels, channel_fields
            )
            if "duration_s" not in supplied:
                duration_s = before.duration_s
            if "total_grams" not in supplied:
                total_grams = before.total_grams
            if "grams_include_waste" not in supplied:
                grams_include_waste = before.grams_include_waste
            if "not_used" not in supplied:
                not_used = [one["channel"] for one in before.channels if one.get("not_used")]
        else:
            channels = merge_channels([], channels, channel_fields)

        if not set(not_used) <= {one.channel for one in channels}:
            raise InvalidInputError("Choose a colour on this plate.")

    _check_figures(channels, total_grams, duration_s)
    if (
        total_grams is None
        and duration_s is None
        and all(c.grams is None or c.channel in not_used for c in channels)
    ):
        raise InvalidInputError("Enter the grams or the print time.")

    # What the owner left out is unknown, and stored as such.
    filaments = figure_events.filaments_for(
        states[plate_id], figure_events.as_filaments(for_filaments)
    )
    channels = figure_events.with_every_filament(filaments, channels)
    is_same = (
        before is not None
        and for_filaments is None
        and before.source == Provenance.MANUAL
        and before.channels == figure_events.typed_channels(channels, not_used)
        and (before.total_grams, before.duration_s) == (total_grams, duration_s)
        and before.grams_include_waste == grams_include_waste
    )

    # Old figures, or ones that couldn't be compared, count again once the owner enters them again.
    is_settled = judged is not None and judged.state in (
        EstimateState.CURRENT,
        EstimateState.INCOMPLETE,
    )

    if before is not None and is_same and is_settled:
        return before.id

    task = figure_store.new_task()
    estimate = figure_events.type_figures(
        session,
        actor,
        plate,
        task,
        channels=channels,
        total_grams=total_grams,
        duration_s=duration_s,
        not_used=not_used,
        for_filaments=for_filaments,
        grams_include_waste=grams_include_waste,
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

    _record_estimate(session, actor, "estimate.set", words, plate, before, estimate, task)

    return estimate.id


def accept_estimate(session: Session, actor: Actor, estimate_id: UUID) -> UUID:
    """ "Use these figures": puts them in use, which only current ones can be. Returns the plate."""
    plate_id = session.scalar(select(Estimate.plate_id).where(Estimate.id == estimate_id))

    if plate_id is None:
        raise NotFoundError("This estimate does not exist.")

    # The plate goes first, as everywhere: two acts on one plate never wait for each other.
    plate = load_plate(session, plate_id, lock=True)
    estimate = session.get(Estimate, estimate_id, populate_existing=True)

    # The undo of the file that brought it was first.
    if estimate is None:
        raise ConflictError("These figures are no longer with their plate.", code="figures_gone")

    task = figure_store.new_task()
    current = plates.current_estimate(session, plate.id)

    if not figure_answers.choose(session, actor, plate, estimate, task):
        return plate.id

    words = history_text.estimate_chosen(
        actor,
        history.model_item(session, plate.model_id),
        _figures_changed(plate, current, estimate),
        Provenance(estimate.source),
    )
    _record_estimate(session, actor, "estimate.accepted", words, plate, current, estimate, task)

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
    task: UUID,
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
        facts={"source": after.source, figure_history.TASK: str(task)},
        changed_values=[undo_values.plate_estimate(plate.id)],
        can_undo=True,
    )

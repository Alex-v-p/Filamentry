"""Loads the sample data through the public functions of the modules, all or nothing.

Everything is marked as a sample and dated on the clock of the recording. There is no running print:
"Two-tone label" comes from the recording itself.
"""

from collections.abc import Mapping
from contextlib import suppress
from decimal import Decimal
from enum import StrEnum
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER, Actor, ActorType
from filamentry.ai import suggestions as ai_suggestions
from filamentry.core.colours import SWATCHES
from filamentry.core.errors import ConflictError
from filamentry.core.signals import Provenance
from filamentry.demo.data import (
    PRINTER,
    DemoFile,
    DemoModel,
    DemoRevision,
    DemoSpoolData,
    at,
    fixed_id,
)
from filamentry.demo.files import open_file
from filamentry.demo.library_data import ARCHIVED, MODELS
from filamentry.demo.plan_data import load_plan
from filamentry.demo.printer_slots import fill_recorded_slots
from filamentry.demo.spool_data import SPOOLS
from filamentry.imports import service as imports
from filamentry.imports.contracts import ChannelRequirement, NewPlate, PlateContent
from filamentry.library import service as library
from filamentry.library.contracts import (
    CreatedModel,
    FileRole,
    GeometryFacts,
    ImportedPrint,
    LibraryQuery,
    NewModel,
    NewModelFile,
    NewPart,
    NewRevision,
    PrintOutcome,
    SuggestionOrigin,
    TagSuggestion,
)
from filamentry.library.saved_filters import SavedFilters, SavedSort
from filamentry.planner import service as planner
from filamentry.spools import service as spools
from filamentry.spools.administration import (
    NewReading,
    NewSpool,
    SpoolDescription,
    SpoolFilter,
)
from filamentry.spools.contracts import DemoSpool

SAMPLE_AI = Actor(ActorType.AI, "sample AI")
SAVED_SEARCH = "Black PETG under 50 g"

type _Revisions = Mapping[tuple[str | None, str], UUID]


class Loaded(StrEnum):
    LOADED = "loaded"
    ALREADY_THERE = "already_there"


def load_demo(session: Session) -> Loaded:
    """Does nothing when it is there already, whatever the owner did to it since."""
    # Two at once: the second one waits and finds it loaded.
    session.execute(select(func.pg_advisory_xact_lock(func.hashtextextended("demo", 0))))
    model_ids = library.ranked_models(session, LibraryQuery(include_archived=True)).model_ids
    present = library.model_summaries(session, model_ids)

    if any(not model.is_demo for model in present):
        raise ConflictError(
            "This library already has models of your own. Load the demo in an empty one.",
            code="library_in_use",
        )

    if present:
        # For a demo from before its files got pictures, or whose job never got to its end.
        for stored_file_id, name in library.model_files_of(session, model_ids):
            imports.queue_pictures(session, stored_file_id, name)

        # For a demo from before the recording was configured; it keeps what was said since.
        fill_recorded_slots(session)

        return Loaded.ALREADY_THERE

    # Of a demo whose models were deleted since. The lock of the planner goes before all others.
    planner.remove_sample_plan(session)

    for spool in _missing_spools(session):
        _add_spool(session, spool)

    fill_recorded_slots(session)

    # The oldest first, so that the history and the IDs are in the order in which it happened.
    for model in sorted((*MODELS, *ARCHIVED), key=lambda one: one.added):
        _add_model(session, model)

    _add_saved_search(session)

    # The plan goes by these hours. They never replace those of the owner.
    planner.load_sample_hours(session)
    load_plan(session)

    return Loaded.LOADED


def _add_saved_search(session: Session) -> None:
    # Refused when the name is there: his own, or that of an earlier time, which stays as it is.
    with library.recorded_as_demo(at("2026-01-13 21:00")), suppress(ConflictError):
        library.create_saved_search(
            session,
            OWNER,
            SAVED_SEARCH,
            SavedFilters(
                materials=("PETG",),
                colours=("Black",),
                max_grams=Decimal(50),
                sort=SavedSort.LEAST_FILAMENT,
            ),
        )


# --- Spools -------------------------------------------------------------------------------------


def _missing_spools(session: Session) -> list[DemoSpoolData]:
    """The sample spools that aren't there. They stay when the sample models are deleted.

    Refused when a spool of the owner has the name of a missing one: two in use can't share it.
    """
    everything = SpoolFilter(include_retired=True)
    _, total = spools.find_spools(session, everything, limit=0, offset=0)
    found, _ = spools.find_spools(session, everything, limit=total, offset=0)
    stock = [spool.stock for spool in found]

    # By both, because the owner can rename a sample spool and its code can be another one.
    codes = {one.code for one in stock if one.simulated}
    labels = {one.label for one in stock if one.simulated}
    missing = [one for one in SPOOLS if one.code not in codes and one.label not in labels]
    own_labels = {
        one.label.lower(): one.label for one in stock if not one.simulated and not one.retired
    }

    for spool in missing:
        if spool.label.lower() in own_labels:
            raise ConflictError(
                f"You have a spool called {own_labels[spool.label.lower()]}, and the demo has one"
                " with that name too. Rename yours, then load the demo again.",
                code="label_in_use",
            )

    return missing


def _add_spool(session: Session, data: DemoSpoolData) -> None:
    moment = at(data.added)
    reading = None

    if data.gross_g is not None:
        reading = NewReading(gross_g=data.gross_g, tare_g=data.tare_g, measured_at=moment)

    spools.add_spool(
        session,
        OWNER,
        NewSpool(
            description=SpoolDescription(
                label=data.label,
                material=data.material,
                colour_name=data.colour,
                colour_hex=SWATCHES[data.colour],
            ),
            reading=reading,
        ),
        demo=DemoSpool(code=data.code, added_at=moment),
    )


# --- Models -------------------------------------------------------------------------------------


def _add_model(session: Session, data: DemoModel) -> None:
    with imports.recorded_as_demo(at(data.added)):
        created = library.create_model(
            session,
            OWNER,
            NewModel(
                name=data.name,
                description=data.description,
                notes=data.notes,
                creator="You" if data.is_own else data.creator,
                origin="own design" if data.is_own else data.origin,
                licence=data.licence,
                source_url=data.link,
                tags=data.tags,
                aliases=data.aliases,
                collections=(data.collection,) if data.collection else (),
                file_name=_first_file(data),
            ),
            demo_id=fixed_id(f"model:{data.key}"),
        )
        parts = _add_parts(session, created, data)

        for file in data.files:
            _attach(session, created.model_id, None, file, data)

        if data.filaments and not data.filaments_entered:
            library.record_filaments(session, created.model_id, data.filaments)

    revisions = _add_revisions(session, created.model_id, parts, data)

    with imports.recorded_as_demo(at(data.added)):
        _add_plates(session, created.model_id, revisions, data)
        _add_ai_tags(session, created.model_id, data)

        if data.is_favourite:
            library.set_favourite(session, OWNER, created.model_id, True)

    _add_prints(session, revisions, data)

    # Now that all is there: on what a tag is based has to be what the model has.
    for tag in data.suggested:
        ai_suggestions.record_sample_tag(
            session,
            created.model_id,
            tag,
            library_proposal_id=_tag_proposal(data, tag),
            fields=["name"],
        )

    if data.opened is not None:
        with library.recorded_as_demo(at(data.opened)):
            library.mark_opened(session, created.model_id)

    if data.archived is not None:
        with library.recorded_as_demo(at(data.archived)):
            library.set_archived(session, OWNER, created.model_id, True)


def _first_file(data: DemoModel) -> str | None:
    in_revisions = [file.name for revision in data.revisions for file in revision.files]
    of_model = [file.name for file in data.files]

    return next(iter([*in_revisions, *of_model]), None)


def _add_parts(session: Session, created: CreatedModel, data: DemoModel) -> dict[str | None, UUID]:
    """The parts by name; None is the only part of a simple model."""
    if not data.parts:
        if data.quantity > 1:
            library.update_part(session, OWNER, created.part_id, quantity=data.quantity)

        if data.filaments_entered:
            library.set_part_filaments(session, OWNER, created.part_id, data.filaments)

        return {None: created.part_id}

    parts: dict[str | None, UUID] = {}

    for part in data.parts:
        # The first one takes the place of the unnamed part that every model starts with.
        parts[part.name] = library.add_part(
            session, OWNER, NewPart(created.model_id, part.name, part.quantity, part.kind)
        )
        library.set_part_filaments(session, OWNER, parts[part.name], [part.filament])

    return parts


def _add_revisions(
    session: Session, model_id: UUID, parts: Mapping[str | None, UUID], data: DemoModel
) -> _Revisions:
    revisions = {}

    for part_name, part_id in parts.items():
        for revision in data.revisions:
            with library.recorded_as_demo(at(revision.added)):
                revision_id = library.add_revision(session, OWNER, _new_revision(part_id, revision))

                for file in revision.files:
                    _attach(session, model_id, revision_id, file, data)

            revisions[part_name, revision.label] = revision_id

    return revisions


def _new_revision(part_id: UUID, data: DemoRevision) -> NewRevision:
    return NewRevision(part_id, data.label, notes=data.notes, fit=data.fit)


def _attach(
    session: Session, model_id: UUID, revision_id: UUID | None, file: DemoFile, data: DemoModel
) -> None:
    with open_file(file, tuple(part.name for part in data.parts)) as stream:
        stored = library.store_file(session, stream)

    is_drawing = file.drawing_bytes is not None
    library.attach_file(
        session,
        OWNER,
        NewModelFile(
            model_id=model_id,
            revision_id=revision_id,
            stored_file_id=stored.id,
            display_name=file.name,
            role=FileRole.CAD_SOURCE if is_drawing else FileRole.MODEL,
        ),
        # The model was made from its first file, and its own entry says so.
        record_event=file.name != _first_file(data),
    )
    if not is_drawing:
        imports.queue_pictures(session, stored.id, file.name)

    size = file.size or file.box

    if size is not None:
        library.record_geometry(
            session,
            stored.id,
            GeometryFacts(
                size_x=size.x,
                size_y=size.y,
                size_z=size.z,
                unit="mm" if file.size else None,
                unit_provenance=Provenance.MANUAL if file.size else None,
                triangle_count=file.triangles,
                component_count=2 if file.packaged else 1,
            ),
        )


def _add_plates(session: Session, model_id: UUID, revisions: _Revisions, data: DemoModel) -> None:
    if not data.plates:
        return

    # Every part of a sample has the plates of its newest revision.
    label = data.revisions[-1].label

    for number, plate in enumerate(data.plates, start=1):
        imports.create_plate(
            session,
            OWNER,
            NewPlate(
                model_id=model_id,
                name=plate.name,
                contents=tuple(
                    PlateContent(revisions[part, label], copies)
                    for part, copies in plate.contents.items()
                ),
                channels=tuple(
                    ChannelRequirement(channel, material, colour, SWATCHES[colour], Decimal(grams))
                    for channel, (material, colour, grams) in enumerate(plate.channels, start=1)
                ),
                total_grams=sum((Decimal(grams) for *_, grams in plate.channels), Decimal(0)),
                duration_s=plate.duration_s,
                slicer_plate_id=plate.number,
                provenance=Provenance.SLICER if plate.from_slicer else Provenance.MANUAL,
                source_key=f"demo:{data.key}:{number}",
            ),
        )


def _tag_proposal(data: DemoModel, tag: str) -> UUID:
    return fixed_id(f"tag:{data.key}:{tag}")


def _add_ai_tags(session: Session, model_id: UUID, data: DemoModel) -> None:
    """The tags that the sample AI proposed, with what became of them."""

    def propose(tag: str) -> UUID:
        proposal_id = _tag_proposal(data, tag)
        library.suggest_tag(
            session, TagSuggestion(SuggestionOrigin.SAMPLE_AI, model_id, tag, {}, proposal_id)
        )

        return proposal_id

    for tag in data.suggested:
        propose(tag)

    for tag in data.accepted_from_ai:
        library.decide_tag(session, OWNER, propose(tag), accept=True)

    for tag in data.added_by_ai:
        library.decide_tag(session, SAMPLE_AI, propose(tag), accept=True)


def _add_prints(session: Session, revisions: _Revisions, data: DemoModel) -> None:
    for one in data.prints:
        finished_at = at(one.finished)
        is_good = one.outcome is PrintOutcome.SUCCESS

        with library.recorded_as_demo(finished_at):
            library.record_imported_print(
                session,
                ImportedPrint(
                    revision_id=revisions[None, one.revision],
                    outcome=one.outcome,
                    finished_at=finished_at,
                    printer_name=PRINTER,
                    material=one.material,
                    colour_name=one.colour,
                    grams=None if one.grams is None else Decimal(one.grams),
                    simulated=True,
                    copies=one.copies,
                    copies_good=one.copies if is_good else 0,
                    copies_failed=0 if is_good else one.copies,
                ),
            )

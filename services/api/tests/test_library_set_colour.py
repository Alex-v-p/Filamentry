"""C45: after "Set colour" the grams are still the slicer's and the model is checked again."""

from dataclasses import replace
from decimal import Decimal
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import (
    NOT_OFFERED,
    OWNER,
    ActivityEntry,
    ActivityFilter,
    TextPart,
    UndoAvailability,
)
from filamentry.activity.models import ActivityRecord
from filamentry.core.errors import ConflictError
from filamentry.core.signals import Provenance
from filamentry.imports import filament_names, undo_values, views
from filamentry.imports import service as imports
from filamentry.imports.contracts import (
    ChannelRequirement,
    EstimateState,
    NewPlate,
    PlateContent,
)
from filamentry.imports.models import Estimate
from filamentry.library import service as library
from filamentry.library.contracts import NewRevision
from filamentry.modules import build_undo_registry
from filamentry.planner import service as planner
from filamentry.planner.contracts import CannotJudgeCode, GramsSource, MaterialState
from tests.test_catalogue_support import MadeLibrary, made_library
from tests.test_spools_support import add_spool

__all__ = ["made_library"]

pytestmark = pytest.mark.postgres


def black(channel: int = 1) -> ChannelRequirement:
    return ChannelRequirement(channel, None, "Black", None, None)


def current(session: Session, plate_id: UUID) -> Estimate:
    session.expire_all()
    [estimate] = [one for one in views.estimates_of(session, plate_id) if one.current]
    found = session.get(Estimate, estimate.id)
    assert found is not None

    return found


def detail_text(entry: ActivityEntry) -> str:
    return "".join(part.text for part in entry.detail or () if isinstance(part, TextPart))


@pytest.fixture
def box(made_library: MadeLibrary, session: Session) -> tuple[UUID, UUID]:
    """The model and its plate with 12.5 g of PETG from the slicer and no colour."""
    model = made_library.add("Box", ("PETG", None))
    plate_id = made_library.plate(model, "1", {("PETG", None): "12.5"})
    add_spool(session, "Black A", 100)

    return model.model_id, plate_id


def test_the_colour_is_added_and_the_figures_stay_the_slicers(
    box: tuple[UUID, UUID], session: Session
) -> None:
    model_id, plate_id = box
    [part] = library.parts_of(session, model_id)
    assert part.best_revision is not None
    # Another revision comes into use, so the figures are old (D3, E9).
    library.add_revision(session, OWNER, NewRevision(part.part_id, "2"))

    filament_names.set_filament_names(session, OWNER, plate_id, [black()])
    estimate = current(session, plate_id)

    assert estimate.source == Provenance.SLICER
    [facts] = imports.model_facts(session, [model_id])[model_id].plates
    assert facts.estimate_state is EstimateState.OLD
    assert estimate.channels[0]["colour_name"] == "Black"
    assert estimate.channels[0]["grams"] == "12.5"
    assert estimate.channels[0]["entered"] == ["colour_name"]

    library.set_preferred(session, OWNER, part.best_revision.revision_id, True)
    verdict = planner.check_models(session, [model_id], loaded_only=False)[model_id]
    plate = planner.model_needs(session, [model_id])[model_id].plates[0]

    assert verdict.state is MaterialState.FITS
    assert plate.source is GramsSource.SLICER
    assert plate.filaments[0].grams == Decimal("12.5")


def test_saying_the_same_again_changes_nothing(box: tuple[UUID, UUID], session: Session) -> None:
    _, plate_id = box
    first = filament_names.set_filament_names(session, OWNER, plate_id, [black()])
    _, entries = activity.list_events(session, ActivityFilter(), limit=1)

    second = filament_names.set_filament_names(session, OWNER, plate_id, [black()])

    assert second == first
    assert activity.list_events(session, ActivityFilter(), limit=1)[1] == entries


def test_through_the_route_a_filament_that_is_not_there_is_refused(
    box: tuple[UUID, UUID], session: Session, client: TestClient
) -> None:
    model_id, plate_id = box
    session.commit()
    url = f"/api/v1/imports/plates/{plate_id}/filament-names"

    refused = client.post(url, json={"channels": [{"channel": 2, "colour_name": "Black"}]})
    saved = client.post(url, json={"channels": [{"channel": 1, "colour_name": "Black"}]})

    assert refused.status_code == 422
    assert saved.status_code == 200
    reason = planner.check_models(session, [model_id], loaded_only=False)[model_id].reason
    assert reason is None or reason.code is not CannotJudgeCode.NO_COLOUR


def test_a_shade_without_the_name_of_its_colour_is_refused(
    box: tuple[UUID, UUID], session: Session, client: TestClient
) -> None:
    _, plate_id = box
    filament_names.set_filament_names(session, OWNER, plate_id, [black()])
    session.commit()

    refused = client.post(
        f"/api/v1/imports/plates/{plate_id}/filament-names",
        json={"channels": [{"channel": 1, "colour_hex": "#111111"}]},
    )

    assert refused.status_code == 422
    assert current(session, plate_id).channels[0]["colour_name"] == "Black"


def test_another_shade_of_the_same_colour_is_told_as_a_change_of_colour(
    box: tuple[UUID, UUID], session: Session
) -> None:
    _, plate_id = box
    filament_names.set_filament_names(session, OWNER, plate_id, [black()])
    shade = replace(black(), colour_hex="#000000")

    filament_names.set_filament_names(session, OWNER, plate_id, [shade])
    [entry], _ = activity.list_events(session, ActivityFilter(), limit=1)

    assert current(session, plate_id).channels[0]["colour_hex"] == "#000000"
    assert entry.summary.startswith("Entered the colour of")
    assert detail_text(entry) == "Black, another shade."


def test_the_history_names_both_values_that_were_unknown(
    made_library: MadeLibrary, session: Session
) -> None:
    model = made_library.add("Cap", (None, None))
    plate_id = made_library.plate(model, "1", {(None, None): "3"})
    named = ChannelRequirement(1, "PETG", "Black", None, None)

    filament_names.set_filament_names(session, OWNER, plate_id, [named])
    [entry], _ = activity.list_events(session, ActivityFilter(), limit=1)

    assert entry.summary.startswith("Entered the material and colour of")
    assert detail_text(entry) == "Unknown to PETG, unknown to black."
    assert entry.undo.availability is UndoAvailability.IMPOSSIBLE
    assert entry.undo.reason == NOT_OFFERED


def test_activity_does_not_offer_undo_for_a_previously_entered_colour(
    box: tuple[UUID, UUID], session: Session
) -> None:
    _, plate_id = box
    filament_names.set_filament_names(session, OWNER, plate_id, [black()])
    [entry], _ = activity.list_events(session, ActivityFilter(), limit=1)
    stored = session.get(ActivityRecord, entry.id)
    assert stored is not None
    # Older entries claimed undo was possible but recorded no figures task to take back.
    stored.undo_possible = True
    stored.undo_reason = None
    stored.undo_depends_on = [undo_values.plate_estimate(plate_id)]
    session.flush()

    shown = activity.get_event(session, entry.id, registry=build_undo_registry())

    assert shown.undo.availability is UndoAvailability.IMPOSSIBLE
    assert shown.undo.reason == NOT_OFFERED


def test_the_known_shade_stays_until_the_colour_becomes_another_one(
    box: tuple[UUID, UUID], session: Session
) -> None:
    _, plate_id = box
    shade = replace(black(), colour_hex="#000000")
    first = filament_names.set_filament_names(session, OWNER, plate_id, [shade])

    assert filament_names.set_filament_names(session, OWNER, plate_id, [black()]) == first

    white = replace(black(), colour_name="White")
    filament_names.set_filament_names(session, OWNER, plate_id, [white])
    channel = current(session, plate_id).channels[0]

    assert (channel["colour_name"], channel["colour_hex"]) == ("White", None)


def test_a_name_of_the_file_is_never_replaced(box: tuple[UUID, UUID], session: Session) -> None:
    _, plate_id = box
    other_material = ChannelRequirement(1, "PLA", "Black", None, None)

    with pytest.raises(ConflictError) as refusal:
        filament_names.set_filament_names(session, OWNER, plate_id, [other_material])

    assert refusal.value.code == "named_by_file"
    channel = current(session, plate_id).channels[0]
    assert (channel["material"], channel["colour_name"]) == ("PETG", None)

    # Saying what the file says too is fine.
    filament_names.set_filament_names(
        session, OWNER, plate_id, [replace(other_material, material="PETG")]
    )
    assert current(session, plate_id).channels[0]["entered"] == ["colour_name"]


@pytest.fixture
def coded(made_library: MadeLibrary, session: Session) -> UUID:
    """A plate as the slicer files give it: the colour as a code, without a name."""
    model = made_library.add("Lid", ("PETG", None))
    channel = ChannelRequirement(1, None, None, "#F7F7F4", Decimal("12.5"))

    return imports.create_plate(
        session,
        OWNER,
        NewPlate(
            model_id=model.model_id,
            name="Plate 1",
            contents=(PlateContent(model.revisions[None], 1),),
            channels=(channel,),
            total_grams=Decimal("12.5"),
            provenance=Provenance.SLICER,
        ),
    )


def test_a_colour_that_the_file_gives_as_a_code_cannot_be_renamed(
    coded: UUID, session: Session
) -> None:
    with pytest.raises(ConflictError) as refusal:
        filament_names.set_filament_names(session, OWNER, coded, [black()])

    stored = current(session, coded).channels[0]
    assert refusal.value.code == "named_by_file"
    assert (stored["colour_name"], stored["colour_hex"]) == (None, "#F7F7F4")


def test_saying_the_name_that_the_code_already_has_changes_nothing(
    coded: UUID, session: Session
) -> None:
    before = current(session, coded).id
    white = ChannelRequirement(1, None, "white", "#FFFFFF", None)

    filament_names.set_filament_names(session, OWNER, coded, [white])

    estimate = current(session, coded)
    assert (estimate.id, estimate.source) == (before, Provenance.SLICER)
    assert estimate.channels[0]["colour_hex"] == "#F7F7F4"

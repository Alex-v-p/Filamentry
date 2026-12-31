"""What the owner answers about stored figures, new plans, typed figures and the last print."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.core.errors import ConflictError
from filamentry.imports import service
from filamentry.imports.contracts import (
    ChannelRequirement,
    EstimateState,
    FilamentChoice,
    LastPrint,
    NotPlannable,
    PlanFigures,
    PlateChange,
    PlateContent,
    PrintChoice,
)
from filamentry.imports.models import Estimate, ImportRecord, PlateEvent
from tests.test_activity_sentences_support import the_entry, written_out
from tests.test_imports_figures_story import (
    CURRENT,
    NOT_CONFIRMED,
    OLD,
    Story,
    gcode,
    on,
    story,
    three_mf,
)
from tests.test_imports_support import (
    Importer,
    export,
    fake_reader,
    importer,
    into_model,
    library_notes,
    plate,
    project,
)

__all__ = ["fake_reader", "importer", "library_notes", "story"]

pytestmark = pytest.mark.postgres


# --- The tick -------------------------------------------------------------------------------------


def test_a_confirmation_is_stored_once_and_can_be_undone(story: Story) -> None:
    story.file("a.3mf", three_mf(saved=on(10)))
    story.file("p.gcode", gcode(sliced=on(11)))
    shown = story.set_of("p.gcode")
    figure_ids = [shown.summary.estimate_id]

    with pytest.raises(ConflictError) as refused:
        story.do(service.confirm_figures, OWNER, figure_ids, "0" * 32)
    assert refused.value.code == "outcome_changed"

    for _ in range(2):
        story.do(service.confirm_figures, OWNER, figure_ids, shown.outcome_key)

    assert story.set_of("p.gcode").is_confirmed

    with story.factory() as session:
        kinds = select(func.count()).where(PlateEvent.kind == "FiguresConfirmed")
        assert session.scalar(kinds) == 1

    story.undo_last("estimate.confirmed")
    assert story.state is NOT_CONFIRMED


def test_one_tick_for_the_plates_of_one_file(
    importer: Importer, session_factory: sessionmaker[Session]
) -> None:
    """Criterion 56: a confirmation per plate, and one entry in the history."""
    numbers = ("1", "2", "3")
    walls = {"walls": "3"}
    model_id = importer.one(
        "nas.3mf",
        b"nas",
        project(*[plate(one, f"Plate {one}", settings=walls) for one in numbers]),
    ).model_id
    sliced = [
        plate(one, f"Plate {one}", grams="20", has_slice=True).model_copy(
            update={"sliced_settings": {"walls": "4" if one == "2" else "3"}}
        )
        for one in numbers
    ]
    importer.one("nas.gcode.3mf", b"sliced", export(*sliced), into_model(model_id))

    with session_factory() as session, session.begin():
        plates = service.plates_for_model(session, model_id)
        plate_ids = [one.plate_id for one in plates]
        shown = [sets[0] for sets in service.figure_sets(session, plate_ids).values()]
        assert [one.summary.state for one in shown] == [NOT_CONFIRMED, OLD, NOT_CONFIRMED]

        to_tick = [one for one in shown if one.summary.state is NOT_CONFIRMED]
        figure_ids = [one.summary.estimate_id for one in to_tick]
        service.confirm_figures(
            session, OWNER, figure_ids, ".".join(one.outcome_key for one in to_tick)
        )

    with session_factory() as session:
        states = service.estimate_states(session, plate_ids)
        assert list(states.values()) == [CURRENT, OLD, CURRENT]
        entry = the_entry(session, "estimate.confirmed")
        assert written_out(entry.sentence) == "Confirmed the estimates of 2 plates of [nas]"


def test_old_figures_can_not_be_confirmed_or_used(story: Story) -> None:
    story.file("a.3mf", three_mf(saved=on(10), infill="15"))
    story.file("p.gcode", gcode(infill="25"))
    shown = story.set_of("p.gcode")
    assert shown.summary.state is OLD

    with pytest.raises(ConflictError) as refused:
        story.do(service.confirm_figures, OWNER, [shown.summary.estimate_id], shown.outcome_key)
    assert refused.value.code == "cannot_be_confirmed"

    # On a plate where something else is in use.
    story.file("s.gcode.3mf", three_mf(is_sliced=True, grams="20", infill="15"))

    with pytest.raises(ConflictError) as not_used:
        story.do(service.choose_figures, OWNER, shown.summary.estimate_id)
    assert not_used.value.code == "not_current"


# --- A new plan -----------------------------------------------------------------------------------


def plan_for(story: Story, **details: Any) -> PlanFigures | NotPlannable:
    plate_id = story.plate.plate_id
    found: PlanFigures | NotPlannable = story.do(
        service.figures_for_new_plan, [plate_id], **details
    )[plate_id]

    return found


def test_only_current_figures_are_given_to_a_new_plan(story: Story) -> None:
    story.file("a.3mf", three_mf(saved=on(10)))
    plate_id = story.plate.plate_id
    assert plan_for(story) == NotPlannable(plate_id, None)

    story.file("p.gcode", gcode("20", sliced=on(11)))
    assert plan_for(story) == NotPlannable(plate_id, NOT_CONFIRMED)
    # K7 is only about old figures.
    assert plan_for(story, waiting_for_new_slice=[plate_id]) == NotPlannable(
        plate_id, NOT_CONFIRMED
    )

    story.tick("p.gcode")
    planned = plan_for(story)
    assert isinstance(planned, PlanFigures)
    assert (planned.total_grams, planned.is_placeholder) == (Decimal(20), False)

    story.file("b.3mf", three_mf(saved=on(12), walls="4"))
    assert plan_for(story) == NotPlannable(plate_id, OLD)

    placeholder = plan_for(story, waiting_for_new_slice=[plate_id])
    assert isinstance(placeholder, PlanFigures)
    assert (placeholder.total_grams, placeholder.is_placeholder) == (Decimal(20), True)


def test_figures_for_another_filament_have_a_place_of_their_own(story: Story) -> None:
    story.file("a.3mf", three_mf(saved=on(10), grams="13.10"))
    plate_id = story.plate.plate_id
    pla = [FilamentChoice("PLA", "Black")]
    story.do(
        service.set_manual_estimate,
        OWNER,
        plate_id,
        channels=[ChannelRequirement(1, "PLA", "Black", None, Decimal("14.10"))],
        total_grams=None,
        duration_s=3700,
        for_filaments=pla,
    )

    assert (story.in_use, story.state) == ("a.3mf", CURRENT)
    chosen = plan_for(story, filaments={plate_id: pla})
    assert isinstance(chosen, PlanFigures)
    assert chosen.total_grams == Decimal("14.10")
    assert plan_for(story, filaments={plate_id: [FilamentChoice("ABS", "Black")]}) == (
        NotPlannable(plate_id, None)
    )

    # Chain 81: the plate itself gets that filament, and goes back.
    story.do(service.change_plate, OWNER, plate_id, PlateChange(filaments=tuple(pla)))
    assert (story.plate.total_grams, story.state) == (Decimal("14.10"), CURRENT)
    story.undo_last("plate.settings_changed")
    assert (story.in_use, story.state) == ("a.3mf", CURRENT)


def test_a_choice_for_one_print_changes_no_place(story: Story) -> None:
    story.file("a.3mf", three_mf(saved=on(10), grams="13.10"))
    plate_id = story.plate.plate_id
    [twice] = story.do(
        service.compare_for,
        plate_id,
        PrintChoice(copies=(PlateContent(story.revision, 2),), nozzle_mm=Decimal("0.6")),
    )

    assert [one.row for one in twice.verdict.differences] == ["copies", "nozzle"]
    assert story.state is CURRENT


# --- Typed figures and the last print -------------------------------------------------------------


def test_a_colour_that_is_not_used_is_not_unknown(story: Story) -> None:
    """Criterion 24."""
    story.file("a.3mf", three_mf(saved=on(10)))
    plate_id = story.plate.plate_id
    black = ChannelRequirement(1, "PETG", "Black", None, Decimal("12.5"))
    white = ChannelRequirement(2, "PETG", "White", None, None)
    enter = {"channels": [black, white], "total_grams": None, "duration_s": 60}

    story.do(service.set_manual_estimate, OWNER, plate_id, **enter)
    assert (story.plate.total_grams, story.state) == (None, EstimateState.INCOMPLETE)

    story.do(service.set_manual_estimate, OWNER, plate_id, not_used=[2], **enter)
    assert (story.plate.total_grams, story.state) == (Decimal("12.5"), CURRENT)
    assert story.sets[0].not_used == (2,)


def test_the_last_good_print_counts_while_nothing_else_does(story: Story) -> None:
    """Criterion 54, and the same print twice."""
    story.file("a.3mf", three_mf(saved=on(10)))
    plate = story.plate
    black = ChannelRequirement(1, "PETG", "Black", None, Decimal("12.7"))
    printed = LastPrint(
        uuid4(), (black,), 3600, started_at=datetime.now(UTC), contents=plate.contents
    )

    for _ in range(2):
        story.do(service.record_last_print, plate.plate_id, printed)

    assert len(story.sets) == 1
    assert (story.in_use, story.state) == ("last_print", CURRENT)

    story.file("s.gcode.3mf", three_mf(is_sliced=True, grams="13.10"))
    assert (story.in_use, story.state) == ("s.gcode.3mf", CURRENT)


def test_a_last_print_of_which_nothing_is_known_could_not_be_compared(story: Story) -> None:
    story.file("a.3mf", three_mf(saved=on(10)))
    black = ChannelRequirement(1, None, None, None, Decimal("12.7"))
    printed = LastPrint(uuid4(), (black,), 3600, started_at=None)
    story.do(service.record_last_print, story.plate.plate_id, printed)

    assert story.state is EstimateState.COULDNT_COMPARE


# --- Reading again and repeats --------------------------------------------------------------------


def test_chain_88_reading_a_file_again_finds_a_value(story: Story) -> None:
    parsed = three_mf(saved=on(10))
    [plate] = parsed.plates
    without = {key: value for key, value in plate.settings.items() if key != "infill"}
    silent = parsed.model_copy(update={"plates": (plate.model_copy(update={"settings": without}),)})
    story.file("a.3mf", silent)
    story.file("p.gcode", gcode(sliced=on(11)))
    story.tick("p.gcode")
    file_id = story.files["a.3mf"].model_file_id

    with story.factory() as session, session.begin():
        record = session.get_one(ImportRecord, story.files["a.3mf"].id)
        record.found = parsed.model_dump(mode="json")
        session.flush()
        service.read_again(session, OWNER, file_id)

    assert story.state is NOT_CONFIRMED


def test_the_same_figures_from_a_second_file_are_no_second_set(story: Story) -> None:
    story.file("a.3mf", three_mf(saved=on(10)))
    story.file("s.gcode.3mf", three_mf(is_sliced=True, grams="13.10"))
    story.file("again.gcode.3mf", three_mf(is_sliced=True, grams="13.10"))

    [only] = story.sets
    assert only.more_file_ids == (story.files["again.gcode.3mf"].model_file_id,)

    with story.factory() as session:
        assert session.scalar(select(func.count()).select_from(Estimate)) == 1

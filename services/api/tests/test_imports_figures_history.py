"""What the history says about figures, projects and plates (docs/design/D9.md), and its undo."""

from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity import service as activity
from filamentry.activity import undo_requests
from filamentry.activity.contracts import (
    APP,
    CHANGED_SINCE,
    OWNER,
    ActivityFilter,
    LinkedItem,
    UndoAvailability,
)
from filamentry.activity.sentences import write
from filamentry.core.errors import ConflictError
from filamentry.imports import history_text, service
from filamentry.imports.contracts import (
    EstimateState,
    FilamentChoice,
    NewPlate,
    PlateChange,
    PlateContent,
)
from filamentry.imports.figures.facts import ShapeAnswer
from filamentry.library import service as library
from filamentry.library.contracts import NewModel, NewRevision
from filamentry.modules import build_undo_registry
from tests.test_activity_sentences_support import the_entry, written_out
from tests.test_imports_figures_plate_changes import BLACK, plate_by_hand
from tests.test_imports_figures_story import (
    CURRENT,
    NOT_CONFIRMED,
    OLD,
    Story,
    gcode,
    on,
    stl,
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


def read(story: Story, action: str) -> tuple[str, str]:
    with story.factory() as session:
        entry = the_entry(session, action)

    return written_out(entry.sentence), written_out(entry.detail)


def own_text(story: Story, action: str) -> str:
    """The sentence in the history of the model itself."""
    with story.factory() as session:
        entry = the_entry(session, action)

    return next(written_out(one.sentence) for one in entry.items if one.kind == "model")


# --- A newer project (E1, by its save date) -------------------------------------------------------


def test_a_newer_project_takes_over_and_can_be_undone(story: Story) -> None:
    story.file("a.3mf", three_mf(saved=on(10), grams="20", infill="15"))
    story.file("b.3mf", three_mf(saved=on(15), grams="30", infill="25"))
    assert (story.in_use, story.state) == ("b.3mf", CURRENT)

    with story.factory() as session:
        entry = the_entry(session, "plate.project_replaced")

    model = next(one.name for one in entry.items if one.kind == "model")
    assert entry.actor_type is APP.type
    assert written_out(entry.sentence) == f"[b.3mf] is the project of [{model}] now"
    assert written_out(entry.detail) == "Was [a.3mf]. Saved later, on 15 January 2026."
    assert {one.kind for one in entry.items} >= {"file", "plate"}

    registry = build_undo_registry()
    preview = story.do(undo_requests.preview_undo, registry, entry.id)
    assert preview.event_id is None
    assert preview.changes[f"project:{story.plate.plate_id}"]["from"].endswith("b.3mf")
    assert preview.changes[f"project:{story.plate.plate_id}"]["to"] == "a.3mf"
    assert story.in_use == "b.3mf"

    effect = story.do(undo_requests.undo_entry, registry, OWNER, entry.id)
    assert effect.event_id is not None
    undone = effect.event_id
    assert (story.in_use, story.state) == ("a.3mf", CURRENT)
    assert story.plate.project is not None
    assert story.plate.project.model_file_id == story.files["a.3mf"].model_file_id
    # The later file stays in the list as one that lost, and nothing is asked.
    assert story.state_of("b.3mf") is OLD
    assert story.plate.project_questions == ()

    story.do(undo_requests.undo_entry, registry, OWNER, undone)
    assert (story.in_use, story.state) == ("b.3mf", CURRENT)
    assert story.state_of("a.3mf") is OLD


def test_the_two_files_are_not_decided_by_date_again(story: Story) -> None:
    story.file("a.3mf", three_mf(saved=on(10), grams="20", infill="15"))
    story.file("b.3mf", three_mf(saved=on(15), grams="30", infill="25"))
    story.undo_last("plate.project_replaced")

    # Later events work the plate out from what is stored, and an undo from the first event on.
    first = story.revision
    part_id = story.do(library.revision_refs, [first])[first].part_id
    second = story.do(library.add_older_revision, OWNER, NewRevision(part_id, "2"))
    story.use(second)
    story.use(first)
    nozzle = PlateChange(nozzle_mm=Decimal("0.6"))
    story.do(service.change_plate, OWNER, story.plate.plate_id, nozzle)
    story.undo_last("plate.settings_changed")
    assert (story.in_use, story.state) == ("a.3mf", CURRENT)

    # Another file is compared with the project here, by date as ever.
    story.file("c.3mf", three_mf(saved=on(12), grams="40", infill="40"))
    assert (story.in_use, story.state) == ("c.3mf", CURRENT)


def test_a_newer_project_can_not_be_undone_after_a_still_newer_one(story: Story) -> None:
    story.file("a.3mf", three_mf(saved=on(10), infill="15"))
    story.file("b.3mf", three_mf(saved=on(15), infill="25"))
    first = story.last_entry("plate.project_replaced")
    story.file("c.3mf", three_mf(saved=on(20), infill="40"))

    with pytest.raises(ConflictError) as refused:
        story.do(undo_requests.undo_entry, build_undo_registry(), OWNER, first)

    assert refused.value.context["reason"] == CHANGED_SINCE


@pytest.mark.parametrize("choose_new", [True, False])
def test_activity_undo_reopens_the_project_choice(story: Story, choose_new: bool) -> None:
    story.file("a.3mf", three_mf(grams="20"))
    new = story.file("b.3mf", three_mf(grams="30", infill="25"))
    plate_id = story.plate.plate_id
    assert len(story.plate.project_questions) == 1

    story.do(service.answer_project, OWNER, plate_id, new.model_file_id, is_new_file=choose_new)
    chosen = "b.3mf" if choose_new else "a.3mf"
    assert story.in_use == chosen

    entry_id = story.last_entry("plate.project_chosen")
    registry = build_undo_registry()
    preview = story.do(undo_requests.preview_undo, registry, entry_id)
    values = preview.changes[f"project:{plate_id}"]
    assert values["from"].endswith(chosen)
    assert values["to"] == "a.3mf (choose your project)"
    assert not story.plate.project_questions

    story.do(undo_requests.undo_entry, registry, OWNER, entry_id)
    assert story.in_use == "a.3mf"
    assert len(story.plate.project_questions) == 1


def test_the_first_project_of_a_new_revision_replaces_none(story: Story) -> None:
    story.file("a.3mf", three_mf(saved=on(10)))
    story.file("b.3mf", three_mf("square", saved=on(15)))
    story.as_new_revision("b.3mf")

    with story.factory() as session:
        filters = ActivityFilter(actions=("plate.project_replaced",))
        entries, _ = activity.list_events(session, filters, limit=1)

    assert list(entries) == []


# --- Several estimates at once --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("number", "line"),
    [
        (2, "Plate 1 and Plate 2."),
        (5, "Plate 1, Plate 2, Plate 3, Plate 4 and Plate 5."),
        (6, "Plate 1, Plate 2, Plate 3, Plate 4, Plate 5 and 1 more."),
        (12, "Plate 1, Plate 2, Plate 3, Plate 4, Plate 5 and 7 more."),
    ],
)
def test_the_names_of_at_most_five_plates(number: int, line: str) -> None:
    model = LinkedItem("model", UUID(int=100), "NAS")
    plates = [LinkedItem("plate", UUID(int=one), f"Plate {one}") for one in range(1, number + 1)]
    words = history_text.estimates_confirmed(OWNER, model, plates)

    assert words.detail is not None
    assert write(words.sentence, 1000).plain == f"Confirmed the estimates of {number} plates of NAS"
    assert write(words.detail, 1000).plain == line


def confirm_two_plates(importer: Importer, factory: sessionmaker[Session]) -> list[UUID]:
    """Two plates of one sliced file, confirmed together."""
    numbers = ("1", "2")
    of_project = [plate(one, f"Plate {one}", settings={"walls": "3"}) for one in numbers]
    model_id = importer.one("nas.3mf", b"nas", project(*of_project)).model_id
    sliced = [
        plate(one, f"Plate {one}", grams="20", has_slice=True).model_copy(
            update={"sliced_settings": {"walls": "3"}}
        )
        for one in numbers
    ]
    importer.one("nas.gcode.3mf", b"sliced", export(*sliced), into_model(model_id))

    with factory() as session, session.begin():
        plate_ids = [one.plate_id for one in service.plates_for_model(session, model_id)]
        shown = [sets[0] for sets in service.figure_sets(session, plate_ids).values()]
        service.confirm_figures(
            session,
            OWNER,
            [one.summary.estimate_id for one in shown],
            ".".join(one.outcome_key for one in shown),
        )

    return plate_ids


def test_several_estimates_are_undone_together(
    importer: Importer, session_factory: sessionmaker[Session]
) -> None:
    plate_ids = confirm_two_plates(importer, session_factory)

    with session_factory() as session, session.begin():
        entry = the_entry(session, "estimate.confirmed")
        assert written_out(entry.sentence) == "Confirmed the estimates of 2 plates of [nas]"
        assert written_out(entry.detail) == "[Plate 1] and [Plate 2]."

        registry = build_undo_registry()
        shown = activity.get_event(session, entry.id, registry=registry)
        assert shown.undo.availability is UndoAvailability.POSSIBLE

        preview = undo_requests.preview_undo(session, registry, entry.id)
        assert set(preview.changes) == {f"estimate:{plate_id}" for plate_id in plate_ids}
        for number, plate_id in enumerate(plate_ids, start=1):
            values = preview.changes[f"estimate:{plate_id}"]
            assert values["from"].startswith(f"Plate {number}: Estimated")
            assert values["to"].startswith("Not confirmed yet")
        assert list(service.estimate_states(session, plate_ids).values()) == [CURRENT, CURRENT]

        undo_requests.undo_entry(session, registry, OWNER, entry.id)
        states = service.estimate_states(session, plate_ids)
        assert list(states.values()) == [NOT_CONFIRMED, NOT_CONFIRMED]


def test_one_changed_plate_refuses_the_undo_of_all(
    importer: Importer, session_factory: sessionmaker[Session]
) -> None:
    plate_ids = confirm_two_plates(importer, session_factory)

    with session_factory() as session, session.begin():
        service.set_manual_estimate(
            session,
            OWNER,
            plate_ids[1],
            channels=[BLACK],
            total_grams=None,
            duration_s=3600,
        )

    with session_factory() as session, session.begin():
        entry = the_entry(session, "estimate.confirmed")

        with pytest.raises(ConflictError) as refused:
            service.undo_event(session, OWNER, entry.id)

        assert refused.value.code == "cannot_be_undone"
        assert refused.value.context["plate_name"] == "Plate 2"
        assert refused.value.context["reason"] == CHANGED_SINCE
        assert service.estimate_states(session, plate_ids)[plate_ids[0]] is CURRENT


# --- The question about the shape (E12) -----------------------------------------------------------


ANSWERS = [
    (ShapeAnswer.YES, "Yes.", CURRENT),
    (ShapeAnswer.NO, "No. The estimate is old now.", OLD),
    (ShapeAnswer.UNKNOWN, "I don't know. The estimate is old now.", OLD),
]


@pytest.mark.parametrize(("answer", "line", "state"), ANSWERS)
def test_the_shape_of_typed_figures(
    story: Story, answer: ShapeAnswer, line: str, state: EstimateState
) -> None:
    revision_id = plate_by_hand(story)
    story.file("round.stl", stl("round"), revision_id)
    before = story.state
    [figures] = story.sets
    story.do(service.answer_shape, OWNER, figures.summary.estimate_id, answer)

    question = 'Answered "Is this the shape these figures are for?" for [Plate 1] of [Hook]'
    assert read(story, "estimate.shape_answered") == (question, line)
    own = 'You answered "Is this the shape these figures are for?" for [Plate 1]'
    assert own_text(story, "estimate.shape_answered") == own
    assert story.state is state

    story.undo_last("estimate.shape_answered")
    assert story.state is before
    assert story.sets[0].asks_shape


def test_the_shape_of_a_sliced_file_that_was_old_already(story: Story) -> None:
    created = story.do(library.create_model, OWNER, NewModel("Hook"))
    story.model_id = created.model_id
    revision_id = story.do(library.add_revision, OWNER, NewRevision(created.part_id, "1"))
    new = NewPlate(created.model_id, "Plate 1", (PlateContent(revision_id, 1),))
    story.do(service.create_plate, OWNER, new)
    story.file("p.gcode", gcode())
    story.tick("p.gcode")
    copies = PlateChange(copies=(PlateContent(revision_id, 3),))
    story.do(service.change_plate, OWNER, story.plate.plate_id, copies)
    assert story.state is OLD

    story.file("round.stl", stl("round"), revision_id)
    estimate_id = story.set_of("p.gcode").summary.estimate_id
    story.do(service.answer_shape, OWNER, estimate_id, ShapeAnswer.NO)

    # It was old before the answer, so nothing became old now.
    question = 'Answered "Is this the shape you sliced?" for [Plate 1] of [Hook]'
    assert read(story, "estimate.shape_answered") == (question, "No.")


# --- The settings of a plate (E11) ----------------------------------------------------------------


OLD_NOW = "The estimate is old now."
WHITE = (FilamentChoice("PETG", "White"),)
WHITE_PLA = (FilamentChoice("PLA", "White"),)


@pytest.mark.parametrize(
    ("change", "what", "line"),
    [
        (PlateChange(filaments=WHITE), "the colour", "Black to white."),
        (
            PlateChange(filaments=(FilamentChoice("PLA", "Black"),)),
            "the material",
            "PETG to PLA.",
        ),
        (PlateChange(nozzle_mm=Decimal("0.60")), "the nozzle", "0.4 mm to 0.6 mm."),
        (PlateChange(printer_model="Other FDM"), "the printer", "Demo fdm to Other FDM."),
        (
            PlateChange(filaments=WHITE_PLA, nozzle_mm=Decimal("0.6")),
            "3 details",
            "Black to white. PETG to PLA. 0.4 mm to 0.6 mm.",
        ),
    ],
)
def test_changed_settings_of_a_plate(
    story: Story, change: PlateChange, what: str, line: str
) -> None:
    story.file("a.3mf", three_mf(saved=on(10), grams="13"))
    plate_id = story.plate.plate_id
    story.do(service.change_plate, OWNER, plate_id, change)
    assert story.state is OLD

    sentence, detail = read(story, "plate.settings_changed")
    assert sentence.startswith(f"Changed {what} of [Plate 1] of [")
    assert detail == f"{line} {OLD_NOW}"
    assert own_text(story, "plate.settings_changed") == f"You changed {what} of [Plate 1]"

    story.undo_last("plate.settings_changed")
    assert story.state is CURRENT


def test_settings_that_make_no_figures_old_say_nothing_about_them(story: Story) -> None:
    story.file("a.3mf", three_mf(saved=on(10)))
    nozzle = PlateChange(nozzle_mm=Decimal("0.6"))
    story.do(service.change_plate, OWNER, story.plate.plate_id, nozzle)

    assert read(story, "plate.settings_changed")[1] == "0.4 mm to 0.6 mm."


def test_copies_and_settings_in_one_save_are_undone_apart(story: Story) -> None:
    story.file("a.3mf", three_mf(saved=on(10), grams="13"))
    both = PlateChange(nozzle_mm=Decimal("0.6"), copies=(PlateContent(story.revision, 2),))
    story.do(service.change_plate, OWNER, story.plate.plate_id, both)

    sentence, detail = read(story, "plate.changed")
    assert sentence.startswith("Changed what is on [Plate 1] of [")
    assert detail == "1 copy to 2 copies."

    story.undo_last("plate.settings_changed")
    assert differing_rows(story) == ["copies"]
    story.undo_last("plate.changed")
    assert differing_rows(story) == []


def differing_rows(story: Story) -> list[str]:
    assert story.plate.state is not None

    return [one.row for one in story.plate.state.differences]

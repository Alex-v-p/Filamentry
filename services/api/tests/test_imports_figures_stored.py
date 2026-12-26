"""Chains of docs/design/D3.md again, through the database: files, moves, revisions and undo."""

from decimal import Decimal

import pytest

from filamentry.activity.contracts import CHANGED_SINCE, NOT_OFFERED, OWNER
from filamentry.core.errors import ConflictError
from filamentry.imports import plates, service
from filamentry.imports.contracts import (
    EstimateState,
    ImportTarget,
    ImportTargetKind,
    NewPlate,
    PlateChange,
    PlateContent,
)
from filamentry.imports.figure_catch_up import catch_up
from filamentry.imports.figures.facts import ShapeAnswer
from filamentry.imports.models import ImportRecord, PlateStateRow
from filamentry.library import service as library
from filamentry.library.contracts import NewRevision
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
    fake_reader,
    importer,
    library_notes,
)

__all__ = ["fake_reader", "importer", "library_notes", "story"]

pytestmark = pytest.mark.postgres


def test_chain_61_a_ticked_gcode_through_a_new_revision_and_back(story: Story) -> None:
    story.file("a.3mf", three_mf(saved=on(10)))
    first = story.revision
    story.file("p.gcode", gcode(sliced=on(11)))
    assert (story.in_use, story.state) == ("p.gcode", NOT_CONFIRMED)
    assert story.plate.shape_not_checked

    story.tick("p.gcode")
    assert (story.in_use, story.state) == ("p.gcode", CURRENT)

    story.file("a-2.3mf", three_mf(saved=on(12)))
    assert story.state is CURRENT

    story.file("two.stl", stl("square"), story.revision)
    story.as_new_revision("two.stl")
    assert story.revision != first
    assert story.state is OLD

    story.use(first)
    assert (story.revision, story.state) == (first, CURRENT)


def test_chain_71_a_deleted_file_and_other_content(story: Story) -> None:
    story.file("a.3mf", three_mf(saved=on(10)))
    story.file("p.gcode", gcode(sliced=on(11)))
    story.tick("p.gcode")

    story.do(service.file_deleted, OWNER, story.files["p.gcode"].model_file_id)
    assert (story.in_use, story.state) == ("p.gcode", CURRENT)

    story.file("other.gcode", gcode("21", sliced=on(12)))
    assert (story.in_use, story.state) == ("p.gcode", CURRENT)
    assert story.set_of("other.gcode").summary.place == "beside"

    story.tick("other.gcode")
    assert story.in_use == "other.gcode"
    assert story.set_of("p.gcode").summary.place == "history"


def test_chain_76_the_no_was_about_the_other_shape(story: Story) -> None:
    story.file("p.gcode", gcode())
    [part] = story.do(library.parts_of, story.model_id)
    # One part and one copy, which the review page says about such a file (B94).
    story.do(
        plates.set_contents,
        story.plate.plate_id,
        [PlateContent(part.best_revision.revision_id, 1)],
    )
    story.file("wrong.stl", stl("wrong"), story.revision)
    first = story.revision
    estimate_id = story.set_of("p.gcode").summary.estimate_id
    story.do(service.answer_shape, OWNER, estimate_id, ShapeAnswer.NO)
    assert story.state is OLD

    story.file("right.stl", stl("right"), first)
    second = story.as_new_revision("right.stl")
    assert story.state is NOT_CONFIRMED

    story.tick("p.gcode")
    assert story.state is CURRENT

    story.use(first)
    assert story.state is OLD

    story.use(second)
    assert story.state is CURRENT


def test_chain_77_and_101_a_gcode_for_a_revision_that_is_not_in_use(story: Story) -> None:
    story.file("a.3mf", three_mf(saved=on(5), grams="13.10"))
    part_id = story.do(library.revision_refs, [story.revision])[story.revision].part_id
    first = story.revision
    second = story.do(library.add_older_revision, OWNER, NewRevision(part_id, "2"))
    assert (story.revision, story.state) == (first, CURRENT)

    parsed = gcode("15", sliced=on(4))
    record = story.importer.one(
        "c.gcode", b"c", parsed, ImportTarget(ImportTargetKind.REVISION, revision_id=second)
    )
    # The present flow gives such a file a plate of its own, on which its figures wait.
    with story.factory() as session:
        plates = service.plates_for_model(session, record.model_id)
        [waiting] = [one for plate in plates for one in plate.beside]
        assert waiting.waits_for_revision_id == second
        assert waiting.state is NOT_CONFIRMED

    story.use(second)

    with story.factory() as session:
        plates = service.plates_for_model(session, record.model_id)
        states = {plate.state.state for plate in plates if plate.state}
        assert {plate.contents[0].revision_id for plate in plates} == {second}
        assert states == {OLD, NOT_CONFIRMED}


def test_chain_91_another_shape_is_given_to_a_revision(story: Story) -> None:
    story.file("a.3mf", three_mf(saved=on(10), grams="13.10"))
    revision_id = story.revision
    story.file("wide.stl", stl("wide"), revision_id)
    wide = story.files["wide.stl"]
    assert wide.question["kind"] == "new_revision"

    wide = story.add_to_revision("wide.stl", revision_id)

    plate = story.plate
    assert plate.state is not None
    assert [one.row for one in plate.state.differences] == ["shape"]
    assert plate.project is None
    assert plate.slice_first is not None
    assert (plate.slice_first.model_file_id, plate.slice_first.why) == (wide.model_file_id, "stl")


def test_chain_92_the_project_is_deleted_and_an_older_file_stays_old(story: Story) -> None:
    story.file("hub.3mf", three_mf(saved=on(15), infill="25"))
    story.file("sleeve.3mf", three_mf(saved=on(9), grams="13.10", infill="15"))
    assert story.state_of("sleeve.3mf") is OLD

    hub = story.files["hub.3mf"].model_file_id
    story.do(service.file_deleted, OWNER, hub)
    plate = story.plate
    assert plate.project is not None and plate.project.gone == "deleted"
    assert plate.slice_first is not None
    assert plate.slice_first.model_file_id == story.files["sleeve.3mf"].model_file_id
    assert plate.slice_first.gone_file_id == hub
    assert story.state_of("sleeve.3mf") is OLD

    story.file("new.3mf", three_mf(saved=on(20), infill="15"))
    assert (story.in_use, story.state) == ("sleeve.3mf", CURRENT)


def test_chain_95_and_83_which_one_is_your_project_now(story: Story) -> None:
    story.file("a.3mf", three_mf(saved=None, grams="133.14", infill="25"))
    here = story.files["a.3mf"].model_file_id
    story.file("b.3mf", three_mf(saved=None, grams="100", infill="15"))
    new = story.files["b.3mf"].model_file_id

    [question] = story.plate.project_questions
    assert (question.new_file_id, question.here_file_id) == (new, here)
    assert (story.in_use, story.state) == ("a.3mf", CURRENT)
    assert story.state_of("b.3mf") is EstimateState.COULDNT_COMPARE

    plate_id = story.plate.plate_id
    story.do(service.answer_project, OWNER, plate_id, new, is_new_file=True)
    assert (story.in_use, story.state) == ("b.3mf", CURRENT)
    assert story.state_of("a.3mf") is OLD
    assert story.plate.project_questions == ()

    # A repeat of the answer changes nothing, and undo opens the question again.
    story.do(service.answer_project, OWNER, plate_id, new, is_new_file=True)
    undone = story.undo_last("plate.project_chosen")
    assert len(story.plate.project_questions) == 1
    assert (story.in_use, story.state) == ("a.3mf", CURRENT)

    story.do(service.undo_event, OWNER, undone)
    assert (story.in_use, story.state) == ("b.3mf", CURRENT)


def test_chain_97_the_project_is_moved_to_another_revision(story: Story) -> None:
    story.file("hub.3mf", three_mf(saved=on(15), infill="25", grams="20"))
    b = story.revision
    story.file("s.gcode.3mf", three_mf(is_sliced=True, infill="15", grams="13"))
    assert story.state_of("s.gcode.3mf") is OLD

    part_id = story.do(library.revision_refs, [b])[b].part_id
    c = story.do(library.add_older_revision, OWNER, NewRevision(part_id, "c"))
    hub = story.files["hub.3mf"].model_file_id
    story.do(service.file_moved, OWNER, hub, b, c)

    assert (story.revision, story.in_use, story.state) == (b, "s.gcode.3mf", OLD)
    assert story.plate.project is not None and story.plate.project.gone == "moved"

    story.use(c)
    assert (story.in_use, story.state) == ("hub.3mf", CURRENT)
    assert story.plate.project is not None
    assert story.plate.project.model_file_id == hub
    assert story.plate.project.gone is None

    # Undo: as it was. The change of revision came later and still counts.
    undone = story.undo_last("file.moved_to_revision")
    assert story.do(service.shapes_of, [c]) == {}
    story.use(b)
    assert (story.in_use, story.state) == ("hub.3mf", CURRENT)
    assert story.state_of("s.gcode.3mf") is OLD
    assert story.plate.project is not None and story.plate.project.gone is None
    assert story.do(service.shape_file, b) == story.files["s.gcode.3mf"].model_file_id
    assert hub in story.do(service.shapes_of, [b])[b].model_file_ids

    # Undoing the undo moves it again.
    story.do(service.undo_event, OWNER, undone)
    assert story.plate.project is not None and story.plate.project.gone == "moved"
    assert story.do(service.shape_file, c) == hub
    assert hub not in story.do(service.shapes_of, [b])[b].model_file_ids


def test_a_file_that_moves_away_and_back_is_there_again(story: Story) -> None:
    story.file("hub.3mf", three_mf(saved=on(15), grams="20"))
    b = story.revision
    part_id = story.do(library.revision_refs, [b])[b].part_id
    c = story.do(library.add_older_revision, OWNER, NewRevision(part_id, "c"))
    hub = story.files["hub.3mf"].model_file_id

    story.do(service.file_moved, OWNER, hub, b, c)
    assert story.do(service.shapes_of, [b])[b].is_file_gone
    assert story.do(service.shape_file, c) == hub

    story.do(service.file_moved, OWNER, hub, c, b)
    assert story.do(service.shape_file, b) == hub
    assert not story.do(service.shapes_of, [b])[b].is_file_gone
    assert story.do(service.shapes_of, [c])[c].is_file_gone
    assert (story.revision, story.in_use, story.state) == (b, "hub.3mf", CURRENT)
    assert story.plate.project is not None and story.plate.project.gone is None
    assert story.plate.slice_first is not None
    assert story.plate.slice_first.model_file_id == hub

    # Every later read and act finds nothing left to tell the plate.
    with story.factory() as session, session.begin():
        plate_id = story.plate.plate_id
        [state] = catch_up(session, [plate_id]).values()
        number = session.get_one(PlateStateRow, plate_id).last_number
        assert catch_up(session, [plate_id])[plate_id] == state
        assert session.get_one(PlateStateRow, plate_id).last_number == number


def test_a_file_that_moves_on_to_a_third_revision_leaves_the_second(story: Story) -> None:
    story.file("hub.3mf", three_mf(saved=on(15), grams="20"))
    b = story.revision
    part_id = story.do(library.revision_refs, [b])[b].part_id
    c, d = (
        story.do(library.add_older_revision, OWNER, NewRevision(part_id, label))
        for label in ("c", "d")
    )
    hub = story.files["hub.3mf"].model_file_id
    story.do(service.file_moved, OWNER, hub, b, c)
    story.do(service.file_moved, OWNER, hub, c, d)

    shapes = story.do(service.shapes_of, [b, c, d])
    assert [shapes[one].is_file_gone for one in (b, c, d)] == [True, True, False]


def test_chain_98_the_only_file_of_a_shape_is_deleted(story: Story) -> None:
    story.file("a.3mf", three_mf(saved=on(10), grams="13.10"))
    revision_id = story.revision
    story.file("wide.stl", stl("wide"), revision_id)
    file_id = story.add_to_revision("wide.stl", revision_id).model_file_id
    assert story.state is OLD
    assert story.do(service.shapes_of, [revision_id])[revision_id].fingerprints == ("wide",)

    story.do(service.file_deleted, OWNER, file_id)
    assert (story.in_use, story.state) == ("a.3mf", CURRENT)
    assert story.do(service.shapes_of, [revision_id])[revision_id].fingerprints == ("round",)
    assert story.do(service.shape_file, revision_id) == story.files["a.3mf"].model_file_id

    # A deleted file has no undo in the history (D9).
    with pytest.raises(ConflictError) as refused:
        story.undo_last("file.deleted")

    assert refused.value.code == "cannot_be_undone"
    assert refused.value.context["reason"] == NOT_OFFERED
    assert (story.in_use, story.state) == ("a.3mf", CURRENT)


def test_a_move_can_not_be_undone_once_the_file_is_deleted(story: Story) -> None:
    story.file("hub.3mf", three_mf(saved=on(15), grams="20"))
    b = story.revision
    part_id = story.do(library.revision_refs, [b])[b].part_id
    c = story.do(library.add_older_revision, OWNER, NewRevision(part_id, "c"))
    hub = story.files["hub.3mf"].model_file_id
    story.do(service.file_moved, OWNER, hub, b, c)
    story.do(service.file_deleted, OWNER, hub)

    with pytest.raises(ConflictError) as refused:
        story.undo_last("file.moved_to_revision")

    assert refused.value.context["reason"] == CHANGED_SINCE


def test_chain_99_a_nozzle_set_here_until_the_whole_project_comes(story: Story) -> None:
    story.file("a.3mf", three_mf(saved=on(10), grams="13"))
    plate_id = story.plate.plate_id
    change = PlateChange(nozzle_mm=Decimal("0.60"))
    story.do(service.change_plate, OWNER, plate_id, change)
    assert story.plate.state is not None
    [difference] = story.plate.state.differences
    assert (difference.row, difference.now, difference.made_for) == ("nozzle", "0.6", "0.4")

    # The same again changes nothing; undo takes the one change back.
    story.do(service.change_plate, OWNER, plate_id, change)
    story.undo_last("plate.settings_changed")
    assert story.state is CURRENT

    story.do(service.change_plate, OWNER, plate_id, change)
    story.file("b.3mf", three_mf(saved=on(21), grams="14"))
    assert (story.in_use, story.state) == ("b.3mf", CURRENT)


def test_typed_figures_stay_when_the_unit_of_the_stl_changes(story: Story) -> None:
    """E23, through the record that D2 fills with the shape in the new unit."""
    story.file("round.stl", stl("round"))
    revision_id = story.do(library.parts_of, story.model_id)[0].best_revision.revision_id
    contents = (PlateContent(revision_id, 1),)
    assert story.model_id is not None
    new = NewPlate(story.model_id, "Plate 1", contents, total_grams=Decimal(9), duration_s=60)
    story.do(service.create_plate, OWNER, new)
    assert story.state is CURRENT

    with story.factory() as session, session.begin():
        record = session.get_one(ImportRecord, story.files["round.stl"].id)
        record.found = stl("round in inches").model_dump(mode="json")
        session.flush()
        service.unit_changed(session, OWNER, [revision_id])

    assert story.state is CURRENT
    found = story.do(service.shapes_of, [revision_id])[revision_id]
    assert found.fingerprints == ("round in inches",)

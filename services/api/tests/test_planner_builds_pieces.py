"""Projects of a model with several parts: how far they are, and pieces that count once."""

import threading
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.core.database import unit_of_work
from filamentry.core.errors import ConflictError
from filamentry.library import service as library
from filamentry.library import views
from filamentry.library.contracts import NewRevision
from filamentry.library.part_edits import PartsEdited
from filamentry.planner.builds import following, pieces, undoing
from filamentry.planner.builds.counted import PieceKey, good_piece_rows
from filamentry.planner.builds.progress import progress_of
from filamentry.planner.builds.revisions import set_counts
from filamentry.planner.models import ProjectPartRow
from filamentry.planner.plan_contracts import GoodPrint, PieceReason, PlanRefusal, PrintedBefore
from filamentry.planner.plan_models import PieceRow
from filamentry.planner.schemas_builds import PieceMove, PiecesFailed
from filamentry.printer import attempts, completion, contents
from filamentry.printer.contracts import OwnerResult
from filamentry.printer.models import Attempt
from filamentry.printer.saved_form import Confirmation
from filamentry.spools import service as spools
from tests.test_planner_builds_support import PartsScene, enclosure_with_parts

pytestmark = pytest.mark.postgres


@pytest.fixture
def scene(session: Session, monkeypatch: pytest.MonkeyPatch) -> PartsScene:
    return enclosure_with_parts(session, monkeypatch)


def pieces_of(scene: PartsScene, project_id: UUID) -> tuple[int, int, int, int]:
    now = scene.progress(project_id)

    return now.pieces_ready, now.pieces_needed, now.plates_done, now.plates_total


def yes(scene: PartsScene, project_id: UUID, part: str, offered: int = 1) -> PrintedBefore:
    return PrintedBefore(project_id, scene.revisions[part], True, offered)


# --- Progress -------------------------------------------------------------------------------------


def test_seven_good_plates_give_6_of_14_pieces(scene: PartsScene) -> None:
    """D10, criterion 2."""
    project_id = scene.build()
    assert pieces_of(scene, project_id) == (0, 14, 0, 11)

    scene.seven_plates_good(project_id)

    assert pieces_of(scene, project_id) == (6, 14, 7, 11)


def test_two_sets_need_28_pieces_on_20_plates(scene: PartsScene) -> None:
    """D10, criteria 13 and 37: test prints once."""
    project_id = scene.build(sets=2)

    assert pieces_of(scene, project_id) == (0, 28, 0, 20)
    assert scene.part(project_id, "Drive rail").needed == 16


def test_a_partly_good_plate_gives_one_piece_and_is_done(scene: PartsScene) -> None:
    """D10, criterion 5."""
    project_id = scene.build()
    scene.print_plate("06", project_id, good={"Front hood": 1, "Grille": 0})

    assert pieces_of(scene, project_id) == (1, 14, 1, 11)
    assert scene.part(project_id, "Grille").still_to_do == 1


def test_a_print_that_isnt_confirmed_counts_nowhere(scene: PartsScene) -> None:
    project_id = scene.build()
    scene.print_plate("03", project_id, is_confirmed=False)
    rail = scene.part(project_id, "Drive rail")

    assert (rail.ready, rail.to_confirm, rail.still_to_do) == (0, 2, 8)


def test_a_left_out_part_that_came_along_counts(scene: PartsScene) -> None:
    """D10, criterion 37."""
    project_id = scene.build("Grille")
    scene.print_plate("06", project_id)

    assert scene.part(project_id, "Grille").ready == 1
    assert scene.progress(project_id).pieces_needed == 14


def test_the_good_prints_are_those_of_the_build_itself(scene: PartsScene) -> None:
    """W8-23: "This one doesn't work" offers only these."""
    first_id = scene.build()
    first = scene.print_plate("05", first_id)
    second_id = scene.build(another=True)
    assert scene.progress(second_id).good_prints == ()

    second = scene.print_plate("05", second_id, started="2026-01-15 14:00")
    sleeve = scene.revisions["Rear sleeve"]

    assert scene.progress(first_id).good_prints == (GoodPrint(first.id, sleeve, 1),)
    assert scene.progress(second_id).good_prints == (GoodPrint(second.id, sleeve, 1),)


def test_part_print_history_names_the_build_of_a_failed_print(
    client: TestClient, scene: PartsScene
) -> None:
    project_id = scene.build()
    failed = scene.print_plate("05", project_id, good={"Rear sleeve": 0})
    scene.build(another=True)
    loose = scene.print_plate("05", started="2026-01-15 14:00")

    detail = views.model_detail(scene.session, scene.model_id)
    sleeve = next(part for part in detail.parts if part.id == scene.parts["Rear sleeve"])
    projects = {
        one.attempt_id: one.project_id for revision in sleeve.revisions for one in revision.prints
    }

    assert projects == {failed.id: project_id, loose.id: None}


# --- Keep or print again --------------------------------------------------------------------------


def new_revision(scene: PartsScene, part: str) -> UUID:
    revision_id = library.add_revision(
        scene.session, OWNER, NewRevision(scene.parts[part], "2", use_now=True)
    )
    [now] = [
        one
        for one in library.parts_of(scene.session, scene.model_id)
        if one.part_id == scene.parts[part]
    ]
    assert now.best_revision is not None
    assert now.best_revision.revision_id == revision_id

    return revision_id


def follow_revision(scene: PartsScene, part: str) -> UUID:
    """As the job that ``modules.py`` lets the library ask for."""
    revision_id = new_revision(scene, part)
    following.follow_revision(scene.session, scene.parts[part])

    return revision_id


def test_print_again_and_print_anyway(scene: PartsScene) -> None:
    """D10, criteria 3 and 47."""
    project_id = scene.build()
    scene.seven_plates_good(project_id)
    old = scene.revisions["Rear sleeve"]
    follow_revision(scene, "Rear sleeve")

    again = set_counts(scene.session, OWNER, project_id, old, counts=False)
    assert again.progress.pieces_ready == 5

    anyway = set_counts(scene.session, OWNER, project_id, old, counts=True, may_be_printed=True)
    assert anyway.progress.pieces_ready == 6

    assert anyway.event_id is not None
    undoing.undo(scene.session, OWNER, anyway.event_id)
    assert scene.progress(project_id).pieces_ready == 5


def test_the_open_question_about_an_older_revision_is_named_until_it_is_answered(
    scene: PartsScene,
) -> None:
    """D10, Q7: good pieces that stopped counting never disappear without a word."""
    project_id = scene.build()
    scene.seven_plates_good(project_id)
    old = scene.revisions["Rear sleeve"]
    assert scene.progress(project_id).revision_questions == ()

    follow_revision(scene, "Rear sleeve")
    [question] = scene.progress(project_id).revision_questions
    assert (question.revision_id, question.part_id) == (old, scene.parts["Rear sleeve"])
    assert (question.part_name, question.in_use_label, question.pieces) == ("Rear sleeve", "2", 1)
    assert scene.part(project_id, "Rear sleeve").ready == 0

    kept = set_counts(scene.session, OWNER, project_id, old, counts=True)
    assert kept.progress.revision_questions == []
    assert scene.part(project_id, "Rear sleeve").ready == 1

    assert kept.event_id is not None
    undoing.undo(scene.session, OWNER, kept.event_id)
    assert len(scene.progress(project_id).revision_questions) == 1

    set_counts(scene.session, OWNER, project_id, old, counts=False)
    assert scene.progress(project_id).revision_questions == ()


def test_the_answer_also_covers_a_print_that_runs(scene: PartsScene) -> None:
    """D10, criterion 20."""
    project_id = scene.build()
    old = scene.revisions["Rear sleeve"]
    attempt = scene.print_plate("05", project_id, is_confirmed=False)
    follow_revision(scene, "Rear sleeve")
    set_counts(scene.session, OWNER, project_id, old, counts=False)
    completion.confirm(
        scene.session, OWNER, attempt, Confirmation(result=OwnerResult.GOOD), "good after all"
    )

    assert scene.part(project_id, "Rear sleeve").ready == 0


def test_the_revision_in_use_always_counts(scene: PartsScene) -> None:
    project_id = scene.build()

    with pytest.raises(ConflictError) as refused:
        set_counts(scene.session, OWNER, project_id, scene.revisions["Frame"], counts=False)

    assert refused.value.code == "revision_in_use"


# --- Finished -------------------------------------------------------------------------------------


def finish_all(scene: PartsScene, project_id: UUID, *without: str) -> None:
    for hour, number in enumerate(
        one for one in ("03", "04", "05", "06", "07", "08", "09", "10", "11") if one not in without
    ):
        scene.print_plate(number, project_id, started=f"2026-01-15 {hour + 1:02}:00")

    following.follow_prints(scene.session)


def test_a_failed_piece_opens_the_finished_project_and_moves_no_grams(scene: PartsScene) -> None:
    """D10, criteria 9 and 12."""
    project_id = scene.build()
    finish_all(scene, project_id)
    assert pieces_of(scene, project_id)[:2] == (14, 14)
    assert scene.project(project_id).state == "finished"
    grams = [one.net_g for one in spools.list_stock(scene.session)]

    panel = scene.run(project_id, "11")
    [attempt_id] = scene.session.scalars(select(Attempt.id).where(Attempt.planned_run_id == panel))
    failed = PiecesFailed(
        attempt_id=attempt_id, revision_id=scene.revisions["Upper panel"], count=1
    )
    pieces.mark_failed(scene.session, OWNER, failed)

    assert pieces_of(scene, project_id)[:2] == (13, 14)
    assert scene.project(project_id).state == "open"
    assert [one.net_g for one in spools.list_stock(scene.session)] == grams


def test_a_lower_number_finishes_an_open_project_only(scene: PartsScene) -> None:
    """D10, criteria 38 and 46."""
    project_id = scene.build()
    finish_all(scene, project_id, "09")
    assert scene.project(project_id).state == "open"

    library.update_part(scene.session, OWNER, scene.parts["Drive rail"], quantity=6)
    following.part_edited(scene.session, scene.model_id, scene.parts["Drive rail"])
    assert pieces_of(scene, project_id)[:2] == (12, 12)
    assert scene.project(project_id).state == "finished"

    library.update_part(scene.session, OWNER, scene.parts["Drive rail"], quantity=9)
    following.part_edited(scene.session, scene.model_id, scene.parts["Drive rail"])
    assert pieces_of(scene, project_id)[:2] == (12, 12)


def remove_upper_panel(scene: PartsScene, *, is_removed: bool, undoes_id: UUID | None) -> UUID:
    """The owner's edit or its undo, as the listener will pass it on."""
    panel = scene.parts["Upper panel"]
    edit_id = uuid4()
    library.update_part(scene.session, OWNER, panel, archived=is_removed)
    following.part_edited(
        scene.session, scene.model_id, panel, edit_id=edit_id, undoes_id=undoes_id
    )

    return edit_id


def test_undoing_the_edit_that_finished_a_project_opens_it(scene: PartsScene) -> None:
    """D10, criterion 45, and the same edit put back."""
    project_id = scene.build()
    scene.session.execute(
        update(ProjectPartRow)
        .where(ProjectPartRow.part_id == scene.parts["Upper panel"])
        .values(matching_group="panels")
    )
    finish_all(scene, project_id, "11")

    removed = remove_upper_panel(scene, is_removed=True, undoes_id=None)
    assert pieces_of(scene, project_id)[:2] == (13, 13)
    assert scene.project(project_id).state == "finished"

    undone = remove_upper_panel(scene, is_removed=False, undoes_id=removed)
    assert pieces_of(scene, project_id)[:2] == (13, 14)
    assert scene.project(project_id).state == "open"
    groups = scene.session.scalars(
        select(ProjectPartRow.matching_group).where(
            ProjectPartRow.project_id == project_id,
            ProjectPartRow.part_id == scene.parts["Upper panel"],
        )
    ).all()
    assert groups == ["panels"]

    again = remove_upper_panel(scene, is_removed=True, undoes_id=undone)
    assert scene.project(project_id).state == "finished"
    remove_upper_panel(scene, is_removed=False, undoes_id=again)
    assert scene.project(project_id).state == "open"


def test_another_edit_leaves_the_finished_project_alone(scene: PartsScene) -> None:
    """D10, criterion 45: only undoing the edit that finished it opens it."""
    project_id = scene.build()
    finish_all(scene, project_id, "11")
    remove_upper_panel(scene, is_removed=True, undoes_id=None)

    remove_upper_panel(scene, is_removed=False, undoes_id=uuid4())

    assert pieces_of(scene, project_id)[:2] == (13, 13)
    assert scene.project(project_id).state == "finished"


# --- Printed before the first build ---------------------------------------------------------------


def test_the_frame_from_before_the_build_counts_only_after_yes(scene: PartsScene) -> None:
    """D10, criterion 54."""
    project_id = scene.build()
    scene.print_plate("04")

    [question] = pieces.printed_before(scene.session, [project_id])
    assert (question.part_name, question.pieces, question.is_in_use) == ("Frame", 1, True)
    assert pieces_of(scene, project_id) == (0, 14, 0, 11)

    pieces.take_printed_before(scene.session, [yes(scene, project_id, "Frame")])

    assert pieces_of(scene, project_id) == (1, 14, 0, 10)
    assert pieces.printed_before(scene.session, [project_id]) == []


def test_no_leaves_the_frame_to_print_and_is_asked_once(scene: PartsScene) -> None:
    """D10, criterion 54."""
    project_id = scene.build()
    scene.print_plate("04")
    answer = PrintedBefore(project_id, scene.revisions["Frame"], False, 1)
    pieces.take_printed_before(scene.session, [answer])

    assert pieces_of(scene, project_id) == (0, 14, 0, 11)
    assert pieces.printed_before(scene.session, [project_id]) == []

    # A frame that is printed for the project does count.
    scene.print_plate("04", project_id, started="2026-01-15 14:00")
    assert scene.part(project_id, "Frame").ready == 1


def test_a_print_that_is_confirmed_later_follows_the_answer(scene: PartsScene) -> None:
    project_id = scene.build()
    scene.print_plate("04")
    pieces.take_printed_before(scene.session, [yes(scene, project_id, "Frame")])
    # It ran before the project was made, and is confirmed only now.
    scene.print_plate("10", started="2026-01-15 09:00")

    following.follow_prints(scene.session)
    following.follow_prints(scene.session)

    assert scene.part(project_id, "Lower panel").ready == 1
    assert len(scene.session.scalars(select(PieceRow)).all()) == 2


def test_a_second_build_starts_at_0_and_isnt_asked(scene: PartsScene) -> None:
    first = scene.build()
    scene.print_plate("04")
    pieces.take_printed_before(
        scene.session, [PrintedBefore(first, scene.revisions["Frame"], False, 1)]
    )
    second = scene.build(another=True)

    assert pieces.printed_before(scene.session, [second]) == []
    assert scene.progress(second).pieces_ready == 0


def test_the_answer_before_calculating_takes_the_pieces(scene: PartsScene) -> None:
    project_id = scene.build()
    scene.print_plate("04")

    answered = set_counts(scene.session, OWNER, project_id, scene.revisions["Frame"], counts=True)

    assert answered.progress.pieces_ready == 1


def test_no_from_two_devices_leaves_the_frame_to_print(scene: PartsScene) -> None:
    project_id = scene.build()
    scene.print_plate("04")
    frame = scene.revisions["Frame"]
    set_counts(scene.session, OWNER, project_id, frame, counts=False)

    second = set_counts(scene.session, OWNER, project_id, frame, counts=False)

    assert second.event_id is None
    scene.print_plate("04", project_id, started="2026-01-15 14:00")
    assert scene.part(project_id, "Frame").ready == 1

    with pytest.raises(ConflictError) as refused:
        set_counts(scene.session, OWNER, project_id, frame, counts=True)

    assert refused.value.code == "already_answered"


def test_a_late_yes_after_another_build_took_the_frame(scene: PartsScene) -> None:
    first, second = scene.build(), scene.build(another=True)
    scene.print_plate("04")
    frame = scene.revisions["Frame"]
    set_counts(scene.session, OWNER, first, frame, counts=True)

    with pytest.raises(ConflictError) as refused:
        set_counts(scene.session, OWNER, second, frame, counts=True)

    assert refused.value.code == PlanRefusal.PIECES_TAKEN
    assert set_counts(scene.session, OWNER, second, frame, counts=False).progress.pieces_ready == 0


def test_a_late_yes_for_an_earlier_revision(scene: PartsScene) -> None:
    first, second = scene.build(), scene.build(another=True)
    scene.print_plate("05")
    old = scene.revisions["Rear sleeve"]
    follow_revision(scene, "Rear sleeve")
    set_counts(scene.session, OWNER, first, old, counts=True)

    with pytest.raises(ConflictError) as refused:
        set_counts(scene.session, OWNER, second, old, counts=True)

    assert refused.value.code == PlanRefusal.PIECES_TAKEN


def test_a_taken_piece_that_fails_is_no_piece_for_the_calculation(scene: PartsScene) -> None:
    project_id = scene.build()
    attempt = scene.print_plate("04")
    pieces.take_printed_before(scene.session, [yes(scene, project_id, "Frame")])
    assert [row.project_id for row in good_piece_rows(scene.session)] == [project_id]

    failed = PiecesFailed(attempt_id=attempt.id, revision_id=scene.revisions["Frame"], count=1)
    pieces.mark_failed(scene.session, OWNER, failed)

    assert good_piece_rows(scene.session) == []
    assert scene.part(project_id, "Frame").still_to_do == 1
    assert scene.part(project_id, "Frame").failed_later


def test_the_database_holds_a_piece_for_one_project(scene: PartsScene) -> None:
    first, second = scene.build(), scene.build(another=True)
    attempt = scene.print_plate("04")
    key = PieceKey(attempt.id, scene.revisions["Frame"], 1)
    pieces.give_to(scene.session, [key], first, PieceReason.PRINTED_BEFORE)

    with pytest.raises(IntegrityError), scene.session.begin_nested():
        pieces.give_to(scene.session, [key], second, PieceReason.PRINTED_BEFORE)


def test_two_sessions_take_the_same_frame_at_the_same_moment(
    scene: PartsScene, session_factory: sessionmaker[Session]
) -> None:
    """D10, criterion 54: the frame counts for one of them, and the other makes nothing."""
    projects = [scene.build(), scene.build(another=True)]
    scene.print_plate("04")
    assert len(pieces.printed_before(scene.session, projects)) == 2
    answers = [yes(scene, one, "Frame") for one in projects]
    scene.session.commit()

    outcomes: list[str] = []
    first_has_taken = threading.Event()

    def make_first() -> None:
        with unit_of_work(session_factory) as session:
            pieces.take_printed_before(session, answers[:1])
            first_has_taken.set()
            # The other one is waiting for the lock by now, or comes after it.
            second.join(timeout=1)

        outcomes.append("made")

    def make_second() -> None:
        first_has_taken.wait(timeout=10)

        try:
            with unit_of_work(session_factory) as session:
                pieces.take_printed_before(session, answers[1:])
        except ConflictError as refusal:
            outcomes.append(refusal.code)

    second = threading.Thread(target=make_second)
    first = threading.Thread(target=make_first)
    run_both(first, second)

    assert sorted(outcomes) == ["made", PlanRefusal.PIECES_TAKEN]

    with unit_of_work(session_factory) as session:
        ready = [progress_of(session, one).pieces_ready for one in projects]
        assert ready == [1, 0]
        assert pieces.printed_before(session, projects) == []


def run_both(first: threading.Thread, second: threading.Thread) -> None:
    second.start()
    first.start()
    first.join(timeout=30)
    second.join(timeout=30)


# --- Spares ---------------------------------------------------------------------------------------


def with_a_spare_rail(scene: PartsScene) -> tuple[UUID, UUID, UUID]:
    """The first project has 10 good rails, the second one none."""
    first = scene.build()
    second = scene.build(another=True)

    for hour, number in enumerate(("03", "07", "08", "09")):
        scene.print_plate(number, first, started=f"2026-01-15 {hour + 1:02}:00")

    loose = scene.print_plate("03", started="2026-01-15 08:00")
    keys = [PieceKey(loose.id, scene.revisions["Drive rail"], one) for one in (1, 2)]
    pieces.give_to(scene.session, keys, first, PieceReason.MOVED)

    return first, second, loose.id


def test_a_spare_moves_once_and_comes_back_with_undo(scene: PartsScene) -> None:
    first, second, attempt_id = with_a_spare_rail(scene)
    move = PieceMove(
        attempt_id=attempt_id,
        revision_id=scene.revisions["Drive rail"],
        count=2,
        from_project_id=first,
        to_project_id=second,
    )

    moved = pieces.move_spare(scene.session, OWNER, move)

    assert scene.part(first, "Drive rail").spare == 0
    assert scene.part(second, "Drive rail").ready == 2

    with pytest.raises(ConflictError) as refused:
        pieces.move_spare(scene.session, OWNER, move)

    assert refused.value.code == "no_spare"

    undoing.undo(scene.session, OWNER, moved.event_id)
    assert scene.part(first, "Drive rail").spare == 2
    assert scene.part(second, "Drive rail").ready == 0


def test_when_a_piece_fails_the_spare_goes_first(scene: PartsScene) -> None:
    first, _, attempt_id = with_a_spare_rail(scene)
    failed = PiecesFailed(attempt_id=attempt_id, revision_id=scene.revisions["Drive rail"], count=1)

    pieces.mark_failed(scene.session, OWNER, failed)

    rail = scene.part(first, "Drive rail")
    assert (rail.ready, rail.spare) == (8, 1)


def fail_rail_of(scene: PartsScene, attempt_id: UUID, project_id: UUID, count: int = 1) -> None:
    failed = PiecesFailed(
        attempt_id=attempt_id,
        revision_id=scene.revisions["Drive rail"],
        count=count,
        project_id=project_id,
    )
    pieces.mark_failed(scene.session, OWNER, failed)


def test_the_failed_piece_is_one_of_the_chosen_build(scene: PartsScene) -> None:
    """W8-23: the other piece of the same print is a spare of another build."""
    first, second, attempt_id = with_a_spare_rail(scene)
    move = PieceMove(
        attempt_id=attempt_id,
        revision_id=scene.revisions["Drive rail"],
        count=1,
        from_project_id=first,
        to_project_id=second,
    )
    pieces.move_spare(scene.session, OWNER, move)

    fail_rail_of(scene, attempt_id, second)

    assert scene.part(first, "Drive rail").spare == 1
    assert scene.part(second, "Drive rail").ready == 0
    assert scene.part(second, "Drive rail").failed_later
    assert not scene.part(first, "Drive rail").failed_later

    with pytest.raises(ConflictError) as refused:
        fail_rail_of(scene, attempt_id, second)

    assert refused.value.code == "fewer_good"
    assert scene.part(first, "Drive rail").spare == 1


def test_a_piece_that_counts_nowhere_stays_when_one_of_the_build_fails(scene: PartsScene) -> None:
    project_id = scene.build()
    loose = scene.print_plate("03")
    rail = scene.revisions["Drive rail"]
    pieces.give_to(
        scene.session, [PieceKey(loose.id, rail, 1)], project_id, PieceReason.PRINTED_BEFORE
    )

    fail_rail_of(scene, loose.id, project_id)

    assert scene.part(project_id, "Drive rail").ready == 0
    assert good_piece_rows(scene.session) == []


def test_a_good_print_with_unknown_contents_is_unknown_and_done(scene: PartsScene) -> None:
    """D10, criterion 44."""
    project_id = scene.build()
    attempt = scene.print_plate("03", project_id, is_confirmed=False)
    forget_contents(scene, attempt.id)

    now = scene.progress(project_id)
    assert (now.pieces_ready, now.plates_unknown, now.plates_done) == (0, 1, 1)


def forget_contents(scene: PartsScene, attempt_id: UUID) -> None:
    attempt = attempts.get_attempt(scene.session, attempt_id, lock=True)
    contents.replace_contents(scene.session, attempt, {}, known=False)
    completion.confirm(
        scene.session, OWNER, attempt, Confirmation(result=OwnerResult.GOOD), "unknown contents"
    )


# --- Parts that became one ------------------------------------------------------------------------


def merge_grille_into_hood(scene: PartsScene) -> UUID:
    shapes = {scene.revisions[name]: ("same shape",) for name in ("Front hood", "Grille")}
    event_id = library.merge_parts(
        scene.session, OWNER, scene.parts["Grille"], scene.parts["Front hood"], shapes=shapes
    )
    assert event_id is not None
    following.follow_edit(
        scene.session,
        PartsEdited(
            model_id=scene.model_id,
            part_ids=(scene.parts["Front hood"], scene.parts["Grille"]),
            edit_id=event_id,
        ),
    )

    return event_id


def test_pieces_of_a_merged_revision_count_once_for_the_one_that_stays(scene: PartsScene) -> None:
    """The print keeps the revision that it was made with; the project needs 2 hoods now."""
    project_id = scene.build()
    scene.print_plate("06", project_id)
    assert scene.part(project_id, "Front hood").ready == 1

    merge_grille_into_hood(scene)
    hood = scene.part(project_id, "Front hood")

    assert (hood.needed, hood.ready) == (2, 2)


def test_a_print_from_before_the_build_is_offered_once_after_a_merge(scene: PartsScene) -> None:
    project_id = scene.build()
    scene.print_plate("06")
    merge_grille_into_hood(scene)
    [question] = pieces.printed_before(scene.session, [project_id])

    assert (question.part_name, question.pieces, question.is_in_use) == ("Front hood", 2, True)

    pieces.take_printed_before(
        scene.session, [yes(scene, project_id, "Front hood", offered=question.pieces)]
    )

    assert scene.part(project_id, "Front hood").ready == 2


def test_a_no_from_before_the_merge_stays_a_no(scene: PartsScene) -> None:
    project_id = scene.build()
    scene.print_plate("06")
    pieces.take_printed_before(
        scene.session,
        [
            yes(scene, project_id, "Front hood"),
            PrintedBefore(project_id, scene.revisions["Grille"], False, 1),
        ],
    )
    merge_grille_into_hood(scene)
    pieces.take_late_pieces(scene.session)

    assert pieces.printed_before(scene.session, [project_id]) == []
    assert scene.part(project_id, "Front hood").ready == 1


def test_a_piece_of_a_merged_revision_can_fail_later(scene: PartsScene) -> None:
    project_id = scene.build()
    attempt = scene.print_plate("06", project_id)
    merge_grille_into_hood(scene)
    pieces.mark_failed(
        scene.session,
        OWNER,
        PiecesFailed(attempt_id=attempt.id, revision_id=scene.revisions["Grille"], count=1),
    )

    assert scene.part(project_id, "Front hood").ready == 1

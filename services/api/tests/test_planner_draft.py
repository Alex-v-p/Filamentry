"""The one draft: a value per field, what is refused, discarding, and storing it with a plan."""

from dataclasses import replace
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import TypeAdapter
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.core.signals import Provenance
from filamentry.imports import service as imports
from filamentry.imports.contracts import (
    ChannelRequirement,
    FilamentChoice,
    NewPlate,
    PlateContent,
)
from filamentry.library import service as library
from filamentry.library.contracts import NewPart, NewRevision
from filamentry.planner import draft, plan_store
from filamentry.planner.builds import links, undoing
from filamentry.planner.builds.adding import add_projects
from filamentry.planner.builds.editing import read_edit_page
from filamentry.planner.builds.stored import find_project
from filamentry.planner.models import ProjectPartRow, ProjectPlateRow, RunRow
from filamentry.planner.schemas_builds import DraftView, EditPlateView, NewProject
from filamentry.planner.schemas_draft import DraftChange
from filamentry.printer import service as printer
from tests.planner_scene import PlannerScene, open_project
from tests.test_planner_builds_support import PartsScene, enclosure_with_parts

pytestmark = pytest.mark.postgres

_READ: TypeAdapter[DraftChange] = TypeAdapter(DraftChange)


@pytest.fixture
def scene(session: Session, monkeypatch: pytest.MonkeyPatch) -> PlannerScene:
    """The enclosure as a model with one part, on Thursday 17:40."""
    return open_project(session, monkeypatch)


def about(scene: PlannerScene, number: str, kind: str, **values: Any) -> dict[str, Any]:
    return {
        "kind": kind,
        "project_id": str(scene.project_id),
        "plate_id": str(scene.plates[number]),
        **values,
    }


def change(session: Session, *bodies: dict[str, Any]) -> DraftView:
    return draft.change_draft(session, [_READ.validate_python(one) for one in bodies])


def plate_row(scene: PlannerScene, number: str) -> ProjectPlateRow:
    return scene.session.scalars(
        select(ProjectPlateRow)
        .where(
            ProjectPlateRow.project_id == scene.project_id,
            ProjectPlateRow.plate_id == scene.plates[number],
        )
        .execution_options(populate_existing=True)
    ).one()


def on_page(scene: PlannerScene, number: str) -> EditPlateView:
    [project] = [
        one for one in read_edit_page(scene.session).projects if one.project_id == scene.project_id
    ]

    return next(one for one in project.plates if one.plate_id == scene.plates[number])


# --- One value per field --------------------------------------------------------------------------


def test_the_last_change_of_a_field_counts_and_each_raises_the_version(
    scene: PlannerScene,
) -> None:
    first = change(scene.session, about(scene, "04", "copies", copies=2))
    second = change(scene.session, about(scene, "04", "copies", copies=3))
    same = change(scene.session, about(scene, "04", "copies", copies=3))

    assert [one.count for one in (first, second, same)] == [1, 1, 1]
    assert first.version < second.version == same.version
    assert on_page(scene, "04").copies == 3
    assert plate_row(scene, "04").copies == 1


def test_the_value_that_is_stored_already_is_no_change(scene: PlannerScene) -> None:
    changed = change(scene.session, about(scene, "04", "needed", is_optional=True))
    back = change(scene.session, about(scene, "04", "needed", is_optional=False))

    assert (changed.count, back.count) == (1, 0)
    assert back.version > changed.version


def test_a_pin_set_on_one_device_is_there_for_the_other(
    scene: PlannerScene, client: TestClient
) -> None:
    """D5, criterion 33."""
    scene.session.commit()
    pin = {"kind": "pin", "run_id": str(scene.runs["06"]), "place": 3}
    saved = client.patch(
        "/api/v1/planner/draft",
        json={"changes": [pin]},
        headers={"Idempotency-Key": str(uuid4())},
    )

    assert saved.status_code == 200
    [entry] = client.get("/api/v1/planner/draft").json()["changes"]
    assert (entry["change"]["place"], entry["sentence"]) == (
        3,
        "Front hood and grille is pinned to place 3",
    )


def test_a_choice_for_a_plate_that_started_is_dropped(scene: PlannerScene) -> None:
    change(
        scene.session,
        {"kind": "pin", "run_id": str(scene.runs["01"]), "place": 2},
        about(scene, "01", "overnight", overnight="never"),
        about(scene, "04", "needed", is_optional=True),
    )
    scene.set_clock("2026-01-15 20:00")
    scene.start("01")

    assert [one.change.kind for one in draft.read_draft(scene.session).changes] == ["needed"]
    assert change(scene.session, about(scene, "01", "needed", is_optional=True)).count == 1


# --- Refused --------------------------------------------------------------------------------------


def test_fewer_copies_than_are_printed_is_refused(scene: PlannerScene) -> None:
    change(scene.session, about(scene, "01", "copies", copies=2))
    draft.store_in_projects(scene.session, draft.used_changes(scene.session))
    scene.set_clock("2026-01-16 12:00")
    scene.finish("01")
    second = scene.session.scalars(
        select(RunRow.id).where(RunRow.plate_id == scene.plates["01"], RunRow.copy_number == 2)
    ).one()
    scene.runs["01"] = second
    scene.finish("01")

    with pytest.raises(InvalidInputError) as refused:
        change(scene.session, about(scene, "01", "copies", copies=1))

    assert refused.value.code == "already_printed"


def test_plates_cant_wait_for_each_other(scene: PlannerScene) -> None:
    after = str(scene.plates["04"])
    change(scene.session, about(scene, "03", "after", after_plate_ids=[after]))

    with pytest.raises(ConflictError) as refused:
        change(
            scene.session,
            about(scene, "04", "fit_check", waiting_plate_ids=[str(scene.plates["03"])]),
            about(scene, "04", "after", after_plate_ids=[str(scene.plates["03"])]),
        )

    assert refused.value.code == "waits_for_each_other"


def test_never_overnight_cant_be_chosen_for_the_frame(scene: PlannerScene) -> None:
    """D5, criterion 30."""
    with pytest.raises(ConflictError) as refused:
        change(scene.session, about(scene, "04", "overnight", overnight="never"))

    assert refused.value.code == "too_long_for_a_day"
    assert refused.value.context["available_s"] == 15 * 3600 + 45 * 60
    assert not on_page(scene, "04").never_overnight_is_possible
    assert change(scene.session, about(scene, "11", "overnight", overnight="never")).count == 1


def test_typed_figures_are_enough_for_a_colour_and_never_for_a_material(
    scene: PlannerScene,
) -> None:
    """D5, criterion 37."""

    def approve(material: str, colour: str) -> DraftView:
        typed = imports.set_manual_estimate(
            scene.session,
            OWNER,
            scene.plates["10"],
            channels=[ChannelRequirement(1, material, colour, None, Decimal(140))],
            total_grams=Decimal(140),
            duration_s=50_000,
            for_filaments=[FilamentChoice(material, colour)],
        )

        return change(
            scene.session,
            {
                "kind": "approval",
                "run_id": str(scene.runs["10"]),
                "channel": 1,
                "is_approved": True,
                "material": material,
                "colour_name": colour,
                "estimate_id": str(typed),
            },
        )

    assert approve("PETG", "White").count == 1

    with pytest.raises(ConflictError) as refused:
        approve("PLA", "White")

    assert refused.value.code == "needs_new_slice"


# --- Order and fit checks -------------------------------------------------------------------------


def test_a_fit_check_sets_the_order_and_taking_the_order_away_ends_the_waiting(
    scene: PlannerScene,
) -> None:
    rail = str(scene.plates["07"])
    change(scene.session, about(scene, "03", "fit_check", waiting_plate_ids=[rail]))
    waiting = on_page(scene, "07")
    assert waiting.after_plate_ids == waiting.waits_for_fit_of == [scene.plates["03"]]

    change(scene.session, about(scene, "07", "after", after_plate_ids=[]))
    free = on_page(scene, "07")
    assert (free.after_plate_ids, free.waits_for_fit_of) == ([], [])

    change(scene.session, about(scene, "03", "fit_check", waiting_plate_ids=[rail]))
    change(scene.session, about(scene, "03", "fit_check", waiting_plate_ids=[]))
    ordered = on_page(scene, "07")
    assert (ordered.after_plate_ids, ordered.waits_for_fit_of) == ([scene.plates["03"]], [])


# --- Discarding -----------------------------------------------------------------------------------


def test_discarding_can_be_undone_and_keeps_a_later_change(scene: PlannerScene) -> None:
    change(
        scene.session,
        about(scene, "04", "copies", copies=2),
        about(scene, "03", "needed", is_optional=True),
    )
    discarded = draft.discard_draft(scene.session, OWNER)
    assert draft.read_draft(scene.session).count == 0
    change(scene.session, about(scene, "04", "copies", copies=5))
    assert discarded.event_id is not None

    undoing.undo(scene.session, OWNER, discarded.event_id)

    assert draft.read_draft(scene.session).count == 2
    assert on_page(scene, "04").copies == 5
    assert draft.discard_draft(scene.session, OWNER).event_id is not None
    assert draft.discard_draft(scene.session, OWNER).event_id is None


# --- With a plan ----------------------------------------------------------------------------------


def snapshot(scene: PlannerScene) -> tuple[Any, ...]:
    assert scene.project_id is not None
    project = find_project(scene.session, scene.project_id)
    of_project = links.Links.read(scene.session, scene.project_id)
    runs = scene.session.scalars(
        select(RunRow)
        .where(RunRow.project_id == scene.project_id)
        .order_by(RunRow.id)
        .execution_options(populate_existing=True)
    ).all()

    return (
        project.deadline_at,
        project.when_late,
        [
            (row.copies, row.is_optional, row.overnight, row.filament_rules, row.is_removed)
            for row in (plate_row(scene, number) for number in sorted(scene.runs))
        ],
        sorted(of_project.order),
        sorted(of_project.waiting),
        [(run.id, run.copy_number, run.is_left_out, run.chosen_spools) for run in runs],
    )


def test_storing_the_draft_and_putting_it_back(scene: PlannerScene) -> None:
    """D5, criterion 33: undo after accepting brings the draft back."""
    session = scene.session
    change(
        session,
        about(scene, "04", "copies", copies=2),
        about(scene, "03", "needed", is_optional=True),
        about(scene, "11", "overnight", overnight="always"),
        about(scene, "05", "removed", is_removed=True),
        about(scene, "10", "print_again", times=1),
        about(scene, "03", "fit_check", waiting_plate_ids=[str(scene.plates["07"])]),
        about(scene, "11", "filament", channel=1, always_spool_id=str(scene.spools["Black D"])),
        {"kind": "left_out", "run_id": str(scene.runs["09"]), "is_left_out": True},
        {
            "kind": "spool",
            "run_id": str(scene.runs["10"]),
            "channel": 1,
            "spool_id": str(scene.spools["Black C"]),
        },
        {"kind": "project_first", "project_id": str(scene.project_id)},
        {
            "kind": "deadline",
            "project_id": str(scene.project_id),
            "deadline_at": "2026-01-18T22:00:00Z",
            "when_late": "do_not_plan",
        },
    )
    before = snapshot(scene)
    used = draft.used_changes(session)
    plan_store.lock_planner(session)

    kept = draft.store_in_projects(session, used)

    assert draft.read_draft(session).count == 0
    assert plate_row(scene, "04").copies == 2
    assert plate_row(scene, "10").copies == 2
    assert plate_row(scene, "05").is_removed
    copies = session.scalars(select(RunRow).where(RunRow.plate_id == scene.plates["04"])).all()
    assert sorted(run.copy_number for run in copies) == [1, 2]
    assert snapshot(scene) != before

    draft.put_back(session, kept, used)

    assert snapshot(scene) == before
    assert draft.used_changes(session) == used


def test_putting_back_a_removed_copy_and_an_earlier_deadline(scene: PlannerScene) -> None:
    """Both hold moments, which are kept as text."""
    session = scene.session
    project_id = str(scene.project_id)

    def deadline(moment: str) -> dict[str, Any]:
        return {
            "kind": "deadline",
            "project_id": project_id,
            "deadline_at": moment,
            "when_late": "plan_anyway",
        }

    change(session, about(scene, "04", "copies", copies=3), deadline("2026-01-18T22:00:00Z"))
    draft.store_in_projects(session, draft.used_changes(session))
    before = snapshot(scene)
    change(session, about(scene, "04", "copies", copies=2), deadline("2026-01-19T22:00:00Z"))
    used = draft.used_changes(session)
    kept = draft.store_in_projects(session, used)
    assert snapshot(scene) != before

    draft.put_back(session, kept, used)
    session.expire_all()

    assert snapshot(scene) == before


def test_a_pin_goes_from_plan_to_plan_and_undo_leaves_it_there(scene: PlannerScene) -> None:
    """A pin that a plan took over was never in the draft, so undo doesn't make it a change."""
    session = scene.session
    first = {"kind": "pin", "run_id": str(scene.runs["06"]), "place": 3}
    second = {"kind": "pin", "run_id": str(scene.runs["08"]), "place": 5}
    change(session, first)
    taken_over = draft.used_changes(session)
    plan_store.lock_planner(session)
    draft.store_in_projects(session, taken_over)
    now = printer.source_state(session).now
    plan_id = plan_store.store_proposal(session, replace(scene.new_plan(), draft=taken_over), now)
    plan_store.mark_accepted(session, plan_id, now)

    # It holds in the accepted plan, so it is no change and the page still shows it.
    assert change(session, first).count == 0
    assert on_page(scene, "06").pinned_places == [3]

    change(session, second)
    drafted = draft.used_changes(session)
    with_both = taken_over | drafted
    kept = draft.store_in_projects(session, with_both)
    assert draft.read_draft(session).count == 0

    draft.put_back(session, kept, with_both)

    assert draft.used_changes(session) == drafted
    assert on_page(scene, "06").pinned_places == [3]


def test_more_copies_beside_the_draft_raise_its_total(scene: PlannerScene) -> None:
    """D5, "There is one draft": 3 becomes 4, and discarding goes back to the project's number."""
    change(scene.session, about(scene, "04", "copies", copies=3))

    added = add_projects(scene.session, OWNER, [NewProject(model_id=scene.model_id)])

    assert added.project_ids == [scene.project_id]
    assert on_page(scene, "04").copies == 4
    draft.discard_draft(scene.session, OWNER)
    assert on_page(scene, "04").copies == 2


# --- "What to print" ------------------------------------------------------------------------------


def test_the_page_changes_nothing_and_adds_up_what_is_left(scene: PlannerScene) -> None:
    before = snapshot(scene)
    change(scene.session, about(scene, "03", "needed", is_optional=True))
    page = read_edit_page(scene.session)
    [project] = page.projects

    assert (page.has_changes, page.can_calculate) == (True, True)
    assert (project.needed.plates, project.with_optional and project.with_optional.plates) == (
        10,
        11,
    )
    assert {one.colour_name: one.plates for one in project.colours} == {"White": 6, "Black": 5}
    assert snapshot(scene) == before


def test_parts_and_colours_choose_other_plates(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    parts: PartsScene = enclosure_with_parts(session, monkeypatch)
    project_id = parts.build()
    chosen = [one.model_dump(mode="json") for one in parts.choices("Rear sleeve")]
    change(session, {"kind": "parts", "project_id": str(project_id), "sets": 2, "parts": chosen})
    [project] = [one for one in read_edit_page(session).projects if one.project_id == project_id]
    copies: dict[UUID, int] = {one.plate_id: one.copies for one in project.plates}

    assert project.sets == 2
    assert parts.plates["05"] not in copies
    assert (copies[parts.plates["04"]], copies[parts.plates["01"]]) == (2, 1)
    # The project itself doesn't change before a plan is accepted.
    assert parts.project(project_id).sets == 1


def included_on_page(parts: PartsScene, project_id: UUID) -> dict[str, bool]:
    [project] = [
        one for one in read_edit_page(parts.session).projects if one.project_id == project_id
    ]
    name_of = {part_id: name for name, part_id in parts.parts.items()}

    return {name_of[one.part_id]: one.is_included for one in project.parts}


def test_the_page_says_which_parts_the_project_prints(parts: PartsScene) -> None:
    project_id = parts.build("Grille")
    stored = included_on_page(parts, project_id)
    assert {name for name, is_included in stored.items() if not is_included} == {
        "Grille",
        "Nut holder",
    }

    choose_parts(parts, project_id, "Rear sleeve")
    drafted = included_on_page(parts, project_id)
    assert {name for name, is_included in drafted.items() if not is_included} == {
        "Rear sleeve",
        "Nut holder",
    }


def test_a_part_without_a_stored_choice_stays_unknown(parts: PartsScene) -> None:
    project_id = parts.build()
    parts.session.execute(
        delete(ProjectPartRow).where(
            ProjectPartRow.project_id == project_id,
            ProjectPartRow.part_id == parts.parts["Grille"],
        )
    )

    assert "Grille" not in included_on_page(parts, project_id)


def with_a_clip_that_got_its_file_later(parts: PartsScene) -> tuple[UUID, UUID, UUID]:
    """The project, the part it has no choice for, and the plate that prints that part."""
    session = parts.session
    clip = library.add_part(session, OWNER, NewPart(parts.model_id, "Clip", quantity=2))
    project_id = parts.build()
    revision_id = library.add_revision(session, OWNER, NewRevision(clip, "1"))
    plate_id = imports.create_plate(
        session,
        OWNER,
        NewPlate(
            model_id=parts.model_id,
            name="Clips",
            contents=(PlateContent(revision_id, 2),),
            channels=(ChannelRequirement(1, "PETG", "Black", None, Decimal(5)),),
            total_grams=Decimal(5),
            duration_s=1800,
            slicer_plate_id="12",
            provenance=Provenance.SLICER,
        ),
    )
    parts.parts["Clip"] = clip

    return project_id, clip, plate_id


@pytest.mark.parametrize("is_included", [True, False])
def test_the_answer_about_a_part_without_a_stored_choice_is_kept(
    parts: PartsScene, is_included: bool
) -> None:
    """W7-1: what "Parts and colours" asks can also be answered."""
    project_id, clip, plate_id = with_a_clip_that_got_its_file_later(parts)
    assert "Clip" not in included_on_page(parts, project_id)

    choose_parts(parts, project_id, *(() if is_included else ("Clip",)))

    assert included_on_page(parts, project_id)["Clip"] is is_included
    [project] = [
        one for one in read_edit_page(parts.session).projects if one.project_id == project_id
    ]
    assert (plate_id in {one.plate_id for one in project.plates}) is is_included

    # Only a plan that is accepted changes the project itself, and Undo takes it back.
    stored = select(ProjectPartRow.is_included).where(
        ProjectPartRow.project_id == project_id, ProjectPartRow.part_id == clip
    )
    drafted = draft.used_changes(parts.session)
    assert parts.session.scalars(stored).all() == []

    before = draft.store_in_projects(parts.session, drafted)
    assert parts.session.scalars(stored).all() == [is_included]

    draft.put_back(parts.session, before, drafted)
    assert parts.session.scalars(stored).all() == []


def test_a_part_that_still_has_no_file_is_refused(parts: PartsScene) -> None:
    project_id = parts.build()
    parts.parts["Clip"] = library.add_part(
        parts.session, OWNER, NewPart(parts.model_id, "Clip", quantity=2)
    )

    with pytest.raises(ConflictError) as refused:
        choose_parts(parts, project_id)

    assert refused.value.code == "part_gone"


# --- Parts and colours of a project that the owner changed ----------------------------------------


@pytest.fixture
def parts(session: Session, monkeypatch: pytest.MonkeyPatch) -> PartsScene:
    return enclosure_with_parts(session, monkeypatch)


def choose_parts(
    parts: PartsScene, project_id: UUID, *left_out: str, sets: int = 1, frame_in: str | None = None
) -> DraftView:
    chosen = [one.model_dump(mode="json") for one in parts.choices(*left_out)]

    if frame_in is not None:
        for one in chosen:
            if one["part_id"] == str(parts.parts["Frame"]):
                one["accepted_filaments"] = [{"material": "PETG", "colour_name": frame_in}]

    return change(
        parts.session,
        {"kind": "parts", "project_id": str(project_id), "sets": sets, "parts": chosen},
    )


def of_plate(parts: PartsScene, project_id: UUID, number: str, kind: str, **values: Any) -> Any:
    return {
        "kind": kind,
        "project_id": str(project_id),
        "plate_id": str(parts.plates[number]),
        **values,
    }


def accept_draft(session: Session) -> None:
    draft.store_in_projects(session, draft.used_changes(session))


def stored_copies(parts: PartsScene, project_id: UUID) -> dict[str, int]:
    """0: removed."""
    rows = parts.session.scalars(
        select(ProjectPlateRow)
        .where(ProjectPlateRow.project_id == project_id)
        .execution_options(populate_existing=True)
    )
    number_of = {plate_id: number for number, plate_id in parts.plates.items()}

    return {number_of[row.plate_id]: 0 if row.is_removed else row.copies for row in rows}


def test_another_colour_keeps_the_copies_and_a_waiting_print_again(parts: PartsScene) -> None:
    session = parts.session
    project_id = parts.build()
    parts.print_plate("10", project_id)
    change(
        session,
        of_plate(parts, project_id, "10", "print_again", times=1),
        of_plate(parts, project_id, "03", "copies", copies=3),
    )
    accept_draft(session)
    again = parts.run(project_id, "10", copy=2)
    before = stored_copies(parts, project_id)

    assert choose_parts(parts, project_id, frame_in="White").count == 1
    accept_draft(session)

    assert (before["10"], before["03"]) == (2, 3)
    assert stored_copies(parts, project_id) == before
    assert parts.run(project_id, "10", copy=2) == again

    # Another set adds what one set takes, on top of the extra ones.
    choose_parts(parts, project_id, sets=2)
    accept_draft(session)
    more = stored_copies(parts, project_id)
    assert (more["10"], more["04"], more["01"]) == (3, 2, 1)


def test_a_removed_plate_comes_back_through_parts_and_colours(parts: PartsScene) -> None:
    session = parts.session
    project_id = parts.build()
    remove = of_plate(parts, project_id, "05", "removed", is_removed=True)
    change(session, remove)
    accept_draft(session)
    assert stored_copies(parts, project_id)["05"] == 0

    assert choose_parts(parts, project_id).count == 1

    # Removing it again is the later change, whatever is stored.
    assert change(session, remove).count == 2
    [project] = [one for one in read_edit_page(session).projects if one.project_id == project_id]
    assert parts.plates["05"] not in {one.plate_id for one in project.plates}

    assert choose_parts(parts, project_id).count == 1
    accept_draft(session)
    assert stored_copies(parts, project_id)["05"] == 1
    assert choose_parts(parts, project_id).count == 0


def test_choosing_the_parts_takes_a_removal_out_of_the_draft(parts: PartsScene) -> None:
    project_id = parts.build()
    change(
        parts.session,
        of_plate(parts, project_id, "05", "removed", is_removed=True),
        of_plate(parts, project_id, "11", "removed", is_removed=True),
    )

    assert choose_parts(parts, project_id).count == 0


def test_a_printed_part_that_is_chosen_again_isnt_printed_again(parts: PartsScene) -> None:
    session = parts.session
    project_id = parts.build()
    parts.print_plate("05", project_id)

    choose_parts(parts, project_id, "Rear sleeve")
    accept_draft(session)
    # Not needed any more, but what was printed stays.
    assert stored_copies(parts, project_id)["05"] == 1

    choose_parts(parts, project_id)
    accept_draft(session)
    assert stored_copies(parts, project_id)["05"] == 1

    choose_parts(parts, project_id, sets=2)
    accept_draft(session)
    assert stored_copies(parts, project_id)["05"] == 2


def test_printed_copies_count_when_the_sets_go_down_and_up_again(parts: PartsScene) -> None:
    session = parts.session
    project_id = parts.build(sets=2)
    parts.print_plate("04", project_id, started="2026-01-15 02:00")
    parts.print_plate("04", project_id, copy=2, started="2026-01-15 04:00")
    change(session, of_plate(parts, project_id, "10", "copies", copies=3))
    accept_draft(session)
    copies = []

    for sets in (1, 2, 3):
        choose_parts(parts, project_id, sets=sets)
        accept_draft(session)
        stored = stored_copies(parts, project_id)
        copies.append((stored["04"], stored["10"]))

    # Plate 10 isn't printed yet, so the extra copy that the owner asked for stays extra.
    assert copies == [(2, 2), (2, 3), (3, 4)]

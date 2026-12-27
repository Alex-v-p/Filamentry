"""The planning list: adding, listing and taking off, without reserving anything."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.catalogue import service as catalogue
from filamentry.core.signals import Provenance
from filamentry.imports import service as imports
from filamentry.imports.contracts import (
    ChannelRequirement,
    FilamentChoice,
    NewPlate,
    PlateContent,
)
from filamentry.imports.figures.facts import ShapeAnswer
from filamentry.library import service as library
from filamentry.library.contracts import NewModel, NewPart, NewRevision
from filamentry.planner import service as planner
from filamentry.planner.contracts import ModelInPlan
from filamentry.planner.models import ProjectPartRow, ProjectRow, RunRow
from filamentry.spools import service as spools
from filamentry.spools.contracts import ReservationLine
from filamentry.spools.models import ReservationRow
from tests.filament_scene import Scene, empty_scene, follow
from tests.test_activity_sentences_support import the_entry, written_out
from tests.test_imports_figures_plate_changes import plate_by_hand
from tests.test_imports_figures_story import Story, gcode, on, stl, story, three_mf
from tests.test_imports_support import fake_reader, importer, library_notes

__all__ = ["fake_reader", "importer", "library_notes", "story"]

ITEMS = "/api/v1/planner/items"
BLACK = ("PETG", "Black", "12.50")
WHITE = ("PETG", "White", "5")

pytestmark = pytest.mark.postgres


@dataclass
class Shop:
    """A model with one part, its plates and some spools, all saved."""

    session: Session
    scene: Scene
    model_id: UUID
    part_id: UUID
    revision_id: UUID
    plates: list[UUID] = field(default_factory=list)

    def plate(
        self, *colours: tuple[str | None, str | None, str | None], duration_s: int | None = 3120
    ) -> UUID:
        self.plates.append(
            imports.create_plate(
                self.session,
                OWNER,
                NewPlate(
                    model_id=self.model_id,
                    name=f"Plate {len(self.plates) + 1}",
                    contents=(PlateContent(self.revision_id, 1),),
                    channels=channels(*colours),
                    duration_s=duration_s,
                ),
            )
        )

        return self.plates[-1]

    def spool(self, name: str, **details: Any) -> str:
        return str(self.scene.add(name, 500, **details))

    def saved(self) -> Shop:
        self.session.commit()

        return self


def channels(
    *colours: tuple[str | None, str | None, str | None],
) -> tuple[ChannelRequirement, ...]:
    return tuple(
        ChannelRequirement(number, material, colour, None, None if g is None else Decimal(g))
        for number, (material, colour, g) in enumerate(colours, start=1)
    )


def new_shop(session: Session, name: str = "Two-piece sample", *, is_demo: bool = False) -> Shop:
    made = library.create_model(session, OWNER, NewModel(name))
    revision_id = library.add_revision(session, OWNER, NewRevision(made.part_id, "1"))

    return Shop(
        session, empty_scene(session, is_demo=is_demo), made.model_id, made.part_id, revision_id
    )


@pytest.fixture
def shop(session: Session, client: TestClient) -> Shop:
    """``client`` sets up the app's settings, so that files go to the test's own folder."""
    return new_shop(session)


def request_for(shop: Shop, **changes: Any) -> dict[str, Any]:
    return {
        "model_id": str(shop.model_id),
        "plate_ids": [str(one) for one in shop.plates],
        **changes,
    }


def add(client: TestClient, shop: Shop, key: str | None = None, **changes: Any) -> Any:
    return client.post(
        ITEMS,
        json=request_for(shop, **changes),
        headers={"Idempotency-Key": key or str(uuid4())},
    )


def chosen(plate_id: UUID, spool_id: str, channel: int = 1, **more: Any) -> dict[str, Any]:
    return {"plate_id": str(plate_id), "channel": channel, "spool_id": spool_id, **more}


def listed(client: TestClient) -> list[dict[str, Any]]:
    response = client.get(ITEMS)
    assert response.status_code == 200, response.text
    items: list[dict[str, Any]] = response.json()["items"]

    return items


def refused(response: Any) -> str:
    assert response.status_code == 409, response.text
    code: str = response.json()["code"]

    return code


def entries(client: TestClient, action: str) -> list[dict[str, Any]]:
    found = client.get("/api/v1/activity").json()["items"]

    return [one for one in found if one["action"] == action]


# --- Adding ---------------------------------------------------------------------------------------


def test_two_plates_and_two_sets_are_one_item_of_four_prints(
    client: TestClient, shop: Shop, session: Session
) -> None:
    """D2, criterion 35."""
    first, second = shop.plate(BLACK), shop.plate(("PETG", "Black", "15"), WHITE)
    shop.saved()

    response = add(client, shop, sets=2)

    assert response.status_code == 201, response.text
    [item] = listed(client)
    assert item["project_id"] == response.json()["project_id"]
    assert (item["model_name"], item["sets"]) == ("Two-piece sample", 2)
    assert (item["prints_total"], item["prints_waiting"]) == (4, 4)
    assert [
        (plate["plate_id"], [one["copy_number"] for one in plate["prints"]])
        for plate in item["plates"]
    ] == [(str(first), [1, 2]), (str(second), [1, 2])]
    assert len(set(response.json()["run_ids"])) == 4
    assert session.scalar(select(func.count()).select_from(ReservationRow)) == 0


def test_the_same_request_twice_adds_one_item(client: TestClient, shop: Shop) -> None:
    """D2, criterion 12."""
    shop.plate(BLACK)
    shop.saved()

    first = add(client, shop, key="one-open-drawer")
    again = add(client, shop, key="one-open-drawer")

    assert again.json() == first.json()
    assert [item["prints_total"] for item in listed(client)] == [1]
    assert len(entries(client, "project.started")) == 1


def test_adding_again_gives_more_copies_in_the_open_project(client: TestClient, shop: Shop) -> None:
    first, second = shop.plate(BLACK), shop.plate(BLACK)
    shop.saved()

    before = add(client, shop, plate_ids=[str(first)]).json()
    version = listed(client)[0]["version"]
    after = add(client, shop, plate_ids=[str(first), str(second)], sets=2).json()

    assert after["project_id"] == before["project_id"]
    [item] = listed(client)
    assert [[one["copy_number"] for one in plate["prints"]] for plate in item["plates"]] == [
        [1, 2, 3],
        [1, 2],
    ]
    assert item["version"] > version
    [changed] = entries(client, "project.changed")
    assert changed["changes"]["prints"] == {"from": 1, "to": 5}


def test_only_whole_sets_make_more_finished_models(client: TestClient, shop: Shop) -> None:
    """D2: copies are sets of the ticked plates."""
    first, _ = shop.plate(BLACK), shop.plate(BLACK)
    shop.saved()

    def sets_and_prints() -> tuple[int, list[int]]:
        [item] = listed(client)

        return item["sets"], [len(plate["prints"]) for plate in item["plates"]]

    assert add(client, shop, sets=2).status_code == 201
    assert sets_and_prints() == (2, [2, 2])

    # One more of plate 1 alone is a spare part, not a third model.
    assert add(client, shop, plate_ids=[str(first)]).status_code == 201
    assert sets_and_prints() == (2, [3, 2])

    assert add(client, shop).status_code == 201
    assert sets_and_prints() == (3, [4, 3])


def test_more_copies_keep_what_the_project_was_made_with(
    client: TestClient, shop: Shop, session: Session
) -> None:
    """Whether the copies printed before still count is the owner's answer, not this one's."""
    first_revision = shop.revision_id
    first = shop.plate(BLACK)
    shop.saved()
    assert add(client, shop, plate_ids=[str(first)]).status_code == 201

    library.update_part(session, OWNER, shop.part_id, quantity=2)
    shop.revision_id = library.add_revision(session, OWNER, NewRevision(shop.part_id, "2"))
    library.set_preferred(session, OWNER, shop.revision_id, True)
    second = shop.plate(BLACK)
    shop.saved()
    assert add(client, shop, plate_ids=[str(second)]).status_code == 201

    [part] = session.scalars(select(ProjectPartRow))
    assert (part.revision_id, part.needed, part.kind) == (first_revision, 1, "needed")


def test_two_devices_at_once_fill_one_project(client: TestClient, shop: Shop) -> None:
    shop.plate(BLACK)
    shop.saved()

    with ThreadPoolExecutor(4) as devices:
        responses = list(devices.map(lambda sets: add(client, shop, sets=sets), [1, 2, 3, 4]))

    assert [one.status_code for one in responses] == [201] * 4
    [item] = listed(client)
    assert [one["copy_number"] for one in item["plates"][0]["prints"]] == list(range(1, 11))


def test_a_plate_is_printed_at_most_99_times(client: TestClient, shop: Shop) -> None:
    shop.plate(BLACK)
    shop.saved()
    assert add(client, shop, sets=98).status_code == 201

    too_many = add(client, shop, sets=2)

    assert refused(too_many) == "too_many_copies"
    assert too_many.json()["context"]["most_sets"] == 1
    assert add(client, shop, sets=1).status_code == 201


@pytest.mark.parametrize("change", [{"sets": 0}, {"sets": 100}, {"plate_ids": []}])
def test_copies_and_plates_have_limits(
    client: TestClient, shop: Shop, change: dict[str, Any]
) -> None:
    shop.plate(BLACK)
    shop.saved()

    assert add(client, shop, **change).status_code == 422


# --- What can't be planned ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("colours", "duration_s", "code"),
    [
        ((), None, "no_estimate"),
        ((BLACK,), None, "incomplete_estimate"),
        ((BLACK, ("PETG", "White", None)), 3120, "incomplete_estimate"),
        ((("PETG", None, "12.50"),), 3120, "spool_needed"),
    ],
)
def test_a_plate_with_something_unknown_adds_nothing(
    client: TestClient,
    shop: Shop,
    colours: tuple[tuple[str | None, str | None, str | None], ...],
    duration_s: int | None,
    code: str,
) -> None:
    shop.plate(BLACK)
    unknown = shop.plate(*colours, duration_s=duration_s)
    shop.saved()

    response = add(client, shop)

    assert refused(response) == code
    assert response.json()["context"]["plate_id"] == str(unknown)
    assert listed(client) == []
    assert entries(client, "project.started") == []


def test_figures_of_the_revision_before_are_never_planned(client: TestClient, shop: Shop) -> None:
    shop.plate(BLACK)
    newer = library.add_revision(shop.session, OWNER, NewRevision(shop.part_id, "2"))
    library.set_preferred(shop.session, OWNER, newer, True)
    shop.saved()

    assert refused(add(client, shop)) == "old_estimate"
    assert refused(add(client, shop, revision_id=str(shop.revision_id))) == "revision_not_in_use"


def add_plate_of(client: TestClient, story: Story) -> Any:
    plate = story.plate

    return client.post(
        ITEMS, json={"model_id": str(plate.model_id), "plate_ids": [str(plate.plate_id)]}
    )


def test_typed_figures_wait_for_the_question_about_the_shape(
    client: TestClient, story: Story
) -> None:
    """D3, E12: the shape came after the figures, so nobody knows whether they are about it."""
    revision_id = plate_by_hand(story)
    story.file("round.stl", stl("round"), revision_id)

    assert refused(add_plate_of(client, story)) == "couldnt_compare"

    [figures] = story.sets
    story.do(imports.answer_shape, OWNER, figures.summary.estimate_id, ShapeAnswer.YES)

    assert add_plate_of(client, story).status_code == 201


def test_a_sliced_file_without_a_shape_waits_for_your_ok(client: TestClient, story: Story) -> None:
    """D2, criterion 41."""
    story.file("a.3mf", three_mf(saved=on(10)))
    story.file("p.gcode", gcode(sliced=on(11)))

    assert refused(add_plate_of(client, story)) == "not_confirmed"

    story.tick("p.gcode")

    assert add_plate_of(client, story).status_code == 201


def test_an_archived_model_and_one_with_parts_are_refused(client: TestClient, shop: Shop) -> None:
    shop.plate(BLACK)
    several = new_other_model(shop, "NAS enclosure")
    # Its plate prints the first part, which has no name until there is a second one.
    hood = NewPart(several.model_id, "Hood", first_part_name="Frame")
    library.add_part(shop.session, OWNER, hood)
    library.set_archived(shop.session, OWNER, shop.model_id, True)
    shop.saved()

    assert refused(add(client, shop)) == "model_archived"
    assert refused(add(client, several)) == "several_parts"


def new_other_model(shop: Shop, name: str) -> Shop:
    made = library.create_model(shop.session, OWNER, NewModel(name))
    revision_id = library.add_revision(shop.session, OWNER, NewRevision(made.part_id, "1"))
    other = Shop(shop.session, shop.scene, made.model_id, made.part_id, revision_id)
    other.plate(BLACK)

    return other


def test_a_plate_of_another_model_is_refused(client: TestClient, shop: Shop) -> None:
    shop.plate(BLACK)
    other = new_other_model(shop, "Cable comb")
    shop.saved()

    assert refused(add(client, shop, plate_ids=[str(other.plates[0])])) == "plate_gone"


# --- Spools ---------------------------------------------------------------------------------------


def test_copies_keep_the_spool_that_was_chosen_for_them(client: TestClient, shop: Shop) -> None:
    plate = shop.plate(BLACK)
    black_c, black_e = shop.spool("Black C"), shop.spool("Black E")
    shop.saved()

    spools = [chosen(plate, black_c), chosen(plate, black_e, set_number=2)]
    assert add(client, shop, sets=2, spools=spools).status_code == 201

    [item] = listed(client)
    assert [one["spools"] for one in item["plates"][0]["prints"]] == [
        [{"channel": 1, "spool_id": black_c, "approved": None}],
        [{"channel": 1, "spool_id": black_e, "approved": None}],
    ]


def test_a_spool_fills_in_a_colour_that_nobody_knows(client: TestClient, shop: Shop) -> None:
    plate = shop.plate(("PETG", None, "12.50"))
    black = shop.spool("Black A")
    shop.saved()

    assert add(client, shop, spools=[chosen(plate, black)]).status_code == 201


def test_another_colour_needs_the_ok_and_figures_of_its_own(client: TestClient, shop: Shop) -> None:
    plate = shop.plate(BLACK)
    white = shop.spool("White")
    shop.saved()
    with_ok = [chosen(plate, white, is_approved=True)]

    assert refused(add(client, shop, spools=[chosen(plate, white)])) == "filament_not_approved"
    # The figures for black are never used for white.
    assert refused(add(client, shop, spools=with_ok)) == "no_estimate_for_filament"

    enter_figures_for(shop, plate, ("PETG", "White", "13.30"))

    # Asked again for every item.
    assert refused(add(client, shop, spools=[chosen(plate, white)])) == "filament_not_approved"
    assert add(client, shop, sets=2, spools=with_ok).status_code == 201
    [item] = listed(client)
    assert [one["spools"][0]["approved"] for one in item["plates"][0]["prints"]] == [
        {"material": "PETG", "colour_name": "White"}
    ] * 2
    # One entry, not one per copy.
    [approval] = entries(client, "filament.approved")
    assert approval["topic"] == "plans"
    assert white in {one["id"] for one in approval["items"]}


@pytest.mark.parametrize(
    ("plates_of_model", "what"),
    [(1, "[Two-piece sample]"), (2, "**Plate 1** of [Two-piece sample]")],
)
def test_an_approval_names_the_plate_when_the_model_has_several(
    client: TestClient, shop: Shop, plates_of_model: int, what: str
) -> None:
    """D9, "another colour or material". Only one plate is added in both cases."""
    first, *_ = [shop.plate(BLACK) for _ in range(plates_of_model)]
    white = shop.spool("White")
    enter_figures_for(shop, first, ("PETG", "White", "13.30"))

    spools = [chosen(first, white, is_approved=True)]
    assert add(client, shop, plate_ids=[str(first)], spools=spools).status_code == 201

    entry = the_entry(shop.session, "filament.approved")
    assert written_out(entry.sentence) == f"Approved **White** instead of **Black** for {what}"


def enter_figures_for(
    shop: Shop, plate_id: UUID, *colours: tuple[str | None, str | None, str | None]
) -> None:
    """Typed for these filaments, whatever the plate itself has."""
    imports.set_manual_estimate(
        shop.session,
        OWNER,
        plate_id,
        channels=channels(*colours),
        total_grams=None,
        duration_s=3240,
        for_filaments=[FilamentChoice(material, colour) for material, colour, _ in colours],
    )
    shop.saved()


def test_a_plate_without_its_own_figures_takes_those_for_the_spool(
    client: TestClient, shop: Shop
) -> None:
    """D2: nobody knows what the plate has, so there is no question and the spool fills it in."""
    plate = shop.plate(duration_s=None)
    white, black = shop.spool("White"), shop.spool("Black A")
    shop.saved()

    assert refused(add(client, shop, spools=[chosen(plate, white)])) == "no_estimate"

    enter_figures_for(shop, plate, ("PETG", "White", "13.30"))

    for choice, code in [
        ([], "no_estimate"),
        ([chosen(plate, black)], "no_estimate_for_filament"),
        ([chosen(plate, white, channel=2)], "no_estimate_for_filament"),
    ]:
        assert refused(add(client, shop, spools=choice)) == code

    assert add(client, shop, spools=[chosen(plate, white)]).status_code == 201
    [item] = listed(client)
    assert item["plates"][0]["prints"][0]["spools"] == [
        {"channel": 1, "spool_id": white, "approved": None}
    ]
    assert entries(client, "filament.approved") == []


def test_figures_for_two_colours_are_not_used_with_the_spools_swapped(
    client: TestClient, shop: Shop
) -> None:
    plate = shop.plate(duration_s=None)
    white, black = shop.spool("White"), shop.spool("Black A")
    enter_figures_for(shop, plate, ("PETG", "White", "13.30"), ("PETG", "Black", "4"))

    swapped = [chosen(plate, black, channel=1), chosen(plate, white, channel=2)]
    assert refused(add(client, shop, spools=swapped)) == "no_estimate_for_filament"

    as_entered = [chosen(plate, white, channel=1), chosen(plate, black, channel=2)]
    assert add(client, shop, spools=as_entered).status_code == 201


def test_a_spool_that_cannot_be_used_is_refused(client: TestClient, shop: Shop) -> None:
    plate = shop.plate(BLACK)
    sample, empty = shop.spool("Black A", is_sample=True), shop.spool("Black B")
    spools.retire_spool(shop.session, OWNER, UUID(empty))
    shop.saved()

    for spool_id, code in [
        (sample, "other_kind_of_spool"),
        (empty, "spool_used_up"),
        (str(uuid4()), "spool_gone"),
    ]:
        assert refused(add(client, shop, spools=[chosen(plate, spool_id)])) == code

    unknown_colour = [chosen(plate, sample, channel=2)]
    assert add(client, shop, spools=unknown_colour).status_code == 422


def test_a_print_of_a_sample_model_is_demo_only_with_the_recording(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    with library.recorded_as_demo(datetime(2026, 1, 10, tzinfo=UTC)):
        shop = new_shop(session, is_demo=True)

    shop.plate(BLACK)
    shop.saved()
    own = add(client, shop)
    follow(monkeypatch, is_demo=True)
    demo = add(client, shop)

    assert (own.status_code, demo.status_code) == (201, 201)
    [item] = listed(client)
    assert [one["is_demo"] for one in item["plates"][0]["prints"]] == [False, True]


# --- Taking it off, and what stands in the way ----------------------------------------------------


def remove(client: TestClient, item: dict[str, Any], key: str | None = None) -> Any:
    return client.post(
        f"{ITEMS}/{item['project_id']}/remove",
        json={"version": item["version"]},
        headers={"Idempotency-Key": key or str(uuid4())},
    )


def test_an_item_is_taken_off_once(client: TestClient, shop: Shop, session: Session) -> None:
    shop.plate(BLACK)
    shop.saved()
    add(client, shop)
    [item] = listed(client)

    assert [remove(client, item, key="take-it-off").status_code for _ in range(2)] == [204, 204]
    assert listed(client) == []
    assert session.scalar(select(func.count()).select_from(RunRow)) == 0
    assert len(entries(client, "project.removed")) == 1
    assert remove(client, item).status_code == 404


def test_copies_added_on_another_device_are_not_taken_off_unseen(
    client: TestClient, shop: Shop
) -> None:
    shop.plate(BLACK)
    shop.saved()
    add(client, shop)
    [seen] = listed(client)
    add(client, shop)

    assert refused(remove(client, seen)) == "changed_elsewhere"
    assert listed(client)[0]["prints_total"] == 2


def test_an_item_with_filament_reserved_stays(client: TestClient, shop: Shop) -> None:
    shop.plate(BLACK)
    black = shop.spool("Black A")
    shop.saved()
    run_id = UUID(add(client, shop).json()["run_ids"][0])
    # 12.50 g x 1.08 + 3 g = 16.5 g, rounded up.
    line = ReservationLine(
        planned_run_id=run_id,
        spool_id=UUID(black),
        channel=1,
        reserved_g=Decimal(17),
        estimate_g=Decimal("12.50"),
        estimate_provenance=Provenance.MANUAL,
        label="Plate 1",
    )
    spools.replace_reservations(shop.session, OWNER, release_runs=[], reserve=[line])
    shop.saved()

    [item] = listed(client)
    assert refused(remove(client, item)) == "in_your_plan"
    assert len(listed(client)) == 1

    spools.replace_reservations(shop.session, OWNER, release_runs=[run_id], reserve=[])
    shop.saved()

    assert remove(client, item).status_code == 204
    assert listed(client) == []


def test_an_item_with_a_print_stays(client: TestClient, shop: Shop) -> None:
    plate = shop.plate(BLACK)
    shop.spool("Black A")
    shop.saved()
    run_id = UUID(add(client, shop).json()["run_ids"][0])
    shop.scene.runs["Plate 1"] = run_id
    shop.scene.start_print("Plate 1", 1, run="Plate 1", plate_id=plate)
    shop.saved()

    [item] = listed(client)
    assert (item["prints_total"], item["prints_waiting"]) == (1, 0)
    assert refused(remove(client, item)) == "has_prints"


def test_the_three_facts_about_a_model_stand_apart(client: TestClient, shop: Shop) -> None:
    plate = shop.plate(BLACK)
    other = new_other_model(shop, "Cable comb")
    shop.saved()
    project_id = UUID(add(client, shop, sets=2).json()["project_id"])
    ids = [shop.model_id, other.model_id]

    assert planner.uses_of(shop.session, ids) == {
        shop.model_id: ModelInPlan((project_id,), prints_waiting=2),
        other.model_id: ModelInPlan(),
    }

    # A print outside the plan: it runs, and both planned prints still wait.
    shop.scene.start_print("Comb", 1, plate_id=plate)
    shop.saved()

    assert planner.uses_of(shop.session, ids)[shop.model_id] == ModelInPlan(
        (project_id,), prints_waiting=2, is_printing=True
    )


def test_a_model_on_the_list_can_still_be_archived(client: TestClient, shop: Shop) -> None:
    """D5, "Archiving": only the accepted plan and a running print stand in the way."""
    shop.plate(BLACK)
    shop.saved()
    add(client, shop)

    done = catalogue.archive(shop.session, OWNER, [shop.model_id], archived=True)
    shop.saved()

    assert done.items[0].refusal is None
    assert shop.session.scalar(select(func.count()).select_from(ProjectRow)) == 1
    assert len(listed(client)) == 1
    assert refused(add(client, shop)) == "model_archived"

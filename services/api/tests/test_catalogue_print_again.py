""" "Print again" and "Plan a print": the answer, adding it to the planning list, and typed figures.
Nothing here starts a print or reserves filament."""

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.core.clock import utc_now
from filamentry.imports import service as imports
from filamentry.imports.contracts import ChannelRequirement, PlanFigures
from filamentry.imports.parsing.types import ParsedFilament, ParsedFile
from filamentry.library import service as library
from filamentry.library.contracts import ImportedPrint, PrintFact, PrintOutcome
from filamentry.planner import service as planner
from filamentry.planner.contracts import HourLine
from filamentry.planner.models import RunRow
from filamentry.spools.models import ReservationRow
from tests.filament_scene import Scene, empty_scene, follow
from tests.test_imports_figures_story import Story, gcode, on, stl, story, three_mf
from tests.test_imports_support import channel, fake_reader, importer, library_notes

__all__ = ["fake_reader", "importer", "library_notes", "story"]

pytestmark = pytest.mark.postgres

API = "/api/v1/catalogue/models"


def printable(parsed: ParsedFile, colour: str = "#111111") -> ParsedFile:
    """As a project that was sliced: it holds something to print."""
    [plate] = parsed.plates
    grams = plate.channels[0].grams

    return parsed.model_copy(
        update={
            "plates": (
                plate.model_copy(
                    update={
                        "has_printable_payload": True,
                        "channels": (
                            channel(None if grams is None else str(grams), colour=colour),
                        ),
                    }
                ),
            )
        }
    )


@pytest.fixture
def scene(session: Session, story: Story, monkeypatch: pytest.MonkeyPatch) -> Scene:
    follow(monkeypatch)

    return empty_scene(session)


class Drawer:
    def __init__(self, client: TestClient, story: Story, scene: Scene) -> None:
        self.client, self.story, self.scene = client, story, scene

    def open(self, **wish: Any) -> dict[str, Any]:
        self.scene.session.commit()
        response = self.client.post(f"{API}/{self.story.model_id}/print-again", json=wish)
        assert response.status_code == 200, response.text
        found: dict[str, Any] = response.json()

        return found

    def add(self, basis: str, key: str | None = None, **wish: Any) -> Any:
        return self.client.post(
            f"{API}/{self.story.model_id}/print-again/plan-item",
            json={"wish": wish, "basis": basis},
            headers={"Idempotency-Key": key or str(uuid4())},
        )

    def save(self, figures_basis: str, **wish: Any) -> Any:
        return self.client.post(
            f"{API}/{self.story.model_id}/print-again/figures",
            json={"wish": wish, "figures_basis": figures_basis},
        )

    def spool(self, name: str) -> str:
        return str(self.scene.spools[name])

    @property
    def plate_id(self) -> str:
        return str(self.story.plate.plate_id)

    def runs(self) -> int:
        self.scene.session.rollback()

        return self.scene.session.scalar(select(func.count()).select_from(RunRow)) or 0


@pytest.fixture
def drawer(client: TestClient, story: Story, scene: Scene) -> Drawer:
    return Drawer(client, story, scene)


def codes(answer: dict[str, Any]) -> list[str]:
    return [one["code"] for one in answer["still_needed"]]


# --- The answer -----------------------------------------------------------------------------------


def test_a_sliced_model_can_be_added_once(drawer: Drawer) -> None:
    drawer.story.file("sleeve-b.3mf", printable(three_mf(saved=on(13), grams="13.1")))
    drawer.scene.add("Black A", 100)
    answer = drawer.open()

    assert (answer["still_needed"], answer["can_add"]) == ([], True)
    assert [one["name"] for one in answer["files"]["files"]] == ["sleeve-b.3mf"]
    assert answer["files"]["slice_first"] == []
    [plate] = answer["plates"]
    assert (plate["lines"][0]["grams"], plate["lines"][0]["grams_from"]) == ("13.1", "slicer")
    [line] = answer["lines"]
    assert (line["need_g"], line["verdict"], line["spools"][0]["left_g"]) == ("18", "enough", "82")
    # The same wish on the same data is the same answer.
    assert drawer.open()["basis"] == answer["basis"]

    key = str(uuid4())
    added = [drawer.add(answer["basis"], key) for _ in range(2)]

    assert [one.status_code for one in added] == [201, 201], added[0].text
    assert added[0].json() == added[1].json()
    assert drawer.runs() == 1
    assert drawer.scene.session.scalar(select(func.count()).select_from(ReservationRow)) == 0
    assert (answer["is_in_plan"], drawer.open()["is_in_plan"]) == (False, True)


def test_the_first_moment_comes_from_the_planner(drawer: Drawer) -> None:
    drawer.story.file("sleeve-b.3mf", printable(three_mf(grams="13.1")))
    assert drawer.open()["times"]["limited"] == "no_hours"

    session = drawer.scene.session
    settings = planner.get_preferences(session)
    whole_day = (HourLine("09:00", "22:00"),)
    values = {name: getattr(settings, name) for name in type(settings).__mro__[1].__annotations__}
    wanted = type(settings).__mro__[1](
        **(values | {"weekday_hours": whole_day, "weekend_hours": whole_day})
    )
    planner.save_preferences(session, OWNER, wanted, version=settings.version)
    times = drawer.open(copies=2)["times"]

    assert (times["limited"], [one["copy"] for one in times["prints"]]) == (None, [1, 2])


@pytest.mark.parametrize(
    ("net_g", "code"), [(None, "spool_never_weighed"), (12, "spool_too_light")]
)
def test_a_spool_that_cant_be_used_is_refused_with_its_reason(
    drawer: Drawer, net_g: int | None, code: str
) -> None:
    drawer.story.file("sleeve-b.3mf", printable(three_mf(grams="13.1")))
    drawer.scene.add("Black A", net_g)
    answer = drawer.open()

    assert codes(answer) == [code]
    refused = drawer.add(answer["basis"])
    assert (refused.status_code, refused.json()["code"]) == (409, code)
    assert refused.json()["context"]["spool"]["label"] == "Black A"
    assert drawer.runs() == 0


def test_a_spool_in_use_is_refused(drawer: Drawer) -> None:
    drawer.story.file("sleeve-b.3mf", printable(three_mf(grams="13.1")))
    drawer.scene.add("Black A", 500)
    drawer.scene.load(1, "Black A")
    before = drawer.open()
    drawer.scene.start_print("Label", 1)
    answer = drawer.open()

    assert codes(answer) == ["spool_in_use"]
    assert drawer.add(answer["basis"]).json()["code"] == "spool_in_use"
    # The page still showed the spool as free.
    assert drawer.add(before["basis"]).json()["code"] == "changed_meanwhile"
    assert drawer.runs() == 0


# --- Which file -----------------------------------------------------------------------------------


def test_a_gcode_gives_figures_and_is_never_the_file(drawer: Drawer) -> None:
    """C41 and C58."""
    drawer.scene.add("Black A", 500)
    drawer.story.file("sleeve-b.3mf", printable(three_mf(saved=on(10), grams="13.1")))
    drawer.story.file("sleeve-b.gcode", gcode("12.6", sliced=on(11)))
    answer = drawer.open()
    assert answer["plates"][0]["lines"][0]["grams"] == "13.1"

    drawer.story.tick("sleeve-b.gcode")
    answer = drawer.open()
    [file] = answer["files"]["files"]
    assert (answer["plates"][0]["lines"][0]["grams"], file["name"]) == ("12.6", "sleeve-b.3mf")

    chosen = drawer.open(file_id=file["model_file_id"])
    assert chosen["plates"][0]["lines"][0]["grams"] == "13.1"
    assert [one["name"] for one in chosen["files"]["choices"]] == ["sleeve-b.3mf"]


def test_old_figures_are_text_and_name_the_file_to_slice(drawer: Drawer) -> None:
    """C37."""
    drawer.scene.add("Black A", 500)
    drawer.story.file("sleeve-b.3mf", printable(three_mf(saved=on(10), grams="13.1")))
    drawer.story.file("sleeve-b-25.3mf", three_mf(saved=on(14), infill="25"))
    answer = drawer.open()
    [plate] = answer["plates"]
    [note] = answer["files"]["slice_first"]

    assert codes(answer) == ["new_estimate"]
    assert (plate["state"], plate["lines"][0]["grams"]) == ("old", None)
    assert plate["figures"]["total_grams"] == "13.1"
    assert (note["reason"], note["slice_first"]["name"], note["because_of"]["name"]) == (
        "sliced_before_change",
        "sleeve-b-25.3mf",
        "sleeve-b.3mf",
    )
    assert answer["files"]["files"] == []


def test_a_chosen_file_with_other_figures_than_the_ones_in_use_is_refused(drawer: Drawer) -> None:
    """C58: a plan goes by the figures in use, so 13.1 g would be shown and 12.6 g planned."""
    drawer.scene.add("Black A", 500)
    drawer.story.file("sleeve-b.3mf", printable(three_mf(saved=on(10), grams="13.1")))
    drawer.story.file("sleeve-b.gcode", gcode("12.6", sliced=on(11)))
    drawer.story.tick("sleeve-b.gcode")
    file_id = str(drawer.story.files["sleeve-b.3mf"].model_file_id)
    answer = drawer.open(file_id=file_id)

    assert answer["plates"][0]["lines"][0]["grams"] == "13.1"
    assert (codes(answer), answer["can_add"]) == (["figures_not_in_use"], False)
    refused = drawer.add(answer["basis"], file_id=file_id)
    assert (refused.status_code, refused.json()["code"]) == (409, "figures_not_in_use")
    assert drawer.runs() == 0

    # Without the choice, or once the owner uses those figures, it can be added.
    assert drawer.open()["can_add"]
    estimate_id = drawer.story.set_of("sleeve-b.3mf").summary.estimate_id
    drawer.story.do(imports.choose_figures, OWNER, estimate_id)
    answer = drawer.open(file_id=file_id)
    added = drawer.add(answer["basis"], file_id=file_id)
    assert added.status_code == 201, added.text


# --- Two colours ----------------------------------------------------------------------------------


def two_colours(parsed: ParsedFile, black: str, white: str) -> ParsedFile:
    [plate] = parsed.plates
    channels = (channel(black), channel(white, colour="#FFFFFF", number=2))

    return parsed.model_copy(
        update={
            "plates": (
                plate.model_copy(
                    update={
                        "channels": channels,
                        "total_grams": None,
                        "colour_change_waste": "probably_missing",
                        "sliced_filaments": tuple(
                            ParsedFilament(
                                channel=one.channel, material="PETG", colour_hex=one.colour_hex
                            )
                            for one in channels
                        ),
                    }
                ),
            )
        }
    )


def black_and_white_project() -> ParsedFile:
    parsed = three_mf(saved=on(10))
    [plate] = parsed.plates
    white = ParsedFilament(channel=2, material="PETG", colour_hex="#FFFFFF")

    return parsed.model_copy(
        update={
            "plates": (plate.model_copy(update={"filaments": (*plate.filaments, white)}),),
        }
    )


@pytest.mark.parametrize("typed", ["grams", "time"])
def test_a_colour_that_is_not_used_stays_out_when_figures_are_typed_again(
    drawer: Drawer, typed: str
) -> None:
    drawer.scene.add("Black A", 500)
    drawer.story.file("sign.3mf", black_and_white_project())
    plate_id = drawer.story.plate.plate_id
    drawer.story.do(
        imports.set_manual_estimate,
        OWNER,
        plate_id,
        channels=[
            ChannelRequirement(1, "PETG", "Black", None, Decimal(15)),
            ChannelRequirement(2, "PETG", "White", None, None),
        ],
        total_grams=None,
        duration_s=3600,
        not_used=[2],
    )
    # Nothing was sliced or printed yet, so the owner chooses the spool.
    line = {"plate_id": str(plate_id), "channel": 1, "spool_id": drawer.spool("Black A")}
    time = {"plate_id": str(plate_id), "duration_s": 7200}
    wish: dict[str, Any] = (
        {"lines": [line | {"is_typed": True, "grams": "20"}]}
        if typed == "grams"
        else {"lines": [line], "times": [time]}
    )
    answer = drawer.open(**wish)

    assert answer["still_needed"] == []
    assert [one["channel"] for one in answer["plates"][0]["lines"]] == [1]
    added = drawer.add(answer["basis"], **wish)
    assert added.status_code == 201, added.text

    with drawer.story.factory() as session:
        planned = imports.figures_for_new_plan(session, [plate_id])[plate_id]

    assert isinstance(planned, PlanFigures)
    expected = (Decimal(20), 3600) if typed == "grams" else (Decimal(15), 7200)
    assert (planned.channels[0].grams, planned.duration_s) == expected
    assert drawer.story.sets[0].not_used == (2,)


def test_typing_one_colour_of_a_gcode_keeps_the_waste_mark(drawer: Drawer) -> None:
    """C39."""
    drawer.scene.add("Black A", 500)
    drawer.scene.add("White", 500)
    drawer.story.file("sign.3mf", black_and_white_project())
    drawer.story.file("sign.gcode", two_colours(gcode(sliced=on(11)), "9.80", "2.60"))
    drawer.story.tick("sign.gcode")
    line = {"plate_id": drawer.plate_id, "channel": 2, "is_typed": True, "grams": "2.80"}

    for wish in ({}, {"lines": [line]}):
        answer = drawer.open(**wish)
        assert answer["still_needed"] == []
        assert answer["plates"][0]["waste_missing"]
        assert [one["waste_missing"] for one in answer["lines"]] == [True, True]

    added = drawer.add(answer["basis"], lines=[line])
    assert added.status_code == 201, added.text
    stored = drawer.open()["plates"][0]
    assert (stored["lines"][1]["grams"], stored["waste_missing"]) == ("2.8", True)

    # With one colour left there is no colour change.
    black = {"plate_id": drawer.plate_id, "channel": 1, "is_typed": True, "grams": "9.80"}
    white = {"plate_id": drawer.plate_id, "channel": 2, "is_typed": True, "not_used": True}
    assert not drawer.open(lines=[black, white])["plates"][0]["waste_missing"]


# --- Typed figures and the last print -------------------------------------------------------------


def test_the_last_good_print_fills_in_its_grams_and_no_time(
    drawer: Drawer, session_factory: sessionmaker[Session]
) -> None:
    """C6: without a sliced file 12.7 g is there, the time is empty and it can't be added."""
    drawer.story.file("sleeve-b.stl", stl("round"))
    drawer.scene.add("Black A", 500)
    model_id = drawer.story.model_id
    assert model_id is not None
    revision_id = _revision(drawer.scene.session, model_id)
    library.record_imported_print(
        drawer.scene.session,
        ImportedPrint(
            revision_id,
            PrintOutcome.SUCCESS,
            finished_at=on(12).at,
            material="PETG",
            colour_name="Black",
            grams=Decimal("12.7"),
            copies=1,
            copies_good=1,
        ),
    )
    answer = drawer.open()
    [plate] = answer["plates"]
    [line] = plate["lines"]

    assert (answer["button"], codes(answer)) == ("print_again", ["print_time"])
    assert (line["grams"], line["grams_from"], plate["duration_s"]) == ("12.7", "last_print", None)
    assert answer["last_print"]["is_filled_in"]
    assert answer["files"]["slice_first"] == [] or answer["files"]["files"] == []

    times = [{"plate_id": plate["plate_id"], "duration_s": 3120}]
    answer = drawer.open(times=times)
    assert answer["still_needed"] == []
    added = drawer.add(answer["basis"], times=times)
    assert added.status_code == 201, added.text


def test_the_last_good_print_is_only_text_once_the_plate_changed(drawer: Drawer) -> None:
    """C46. Its Undo is in ``test_catalogue_print_again_undo.py``."""
    drawer.story.file("sleeve-b.stl", stl("round"))
    drawer.scene.add("Black A", 500)
    _printed(drawer, finished_at=on(12).at)
    assert drawer.open()["plates"][0]["lines"][0]["grams"] == "12.7"

    drawer.story.file("sleeve-b-25.3mf", three_mf(saved=on(14), infill="25"))
    answer = drawer.open()
    assert [one["lines"] for one in answer["plates"]] == [[]]
    assert (answer["last_print"]["grams"], answer["last_print"]["is_filled_in"]) == ("12.7", False)
    assert "grams" in codes(answer)


def test_the_last_good_print_counts_for_a_plate_that_stayed_the_same(drawer: Drawer) -> None:
    drawer.story.file("sleeve-b.3mf", three_mf(saved=on(10)))
    drawer.scene.add("Black A", 500)
    _printed(drawer, finished_at=utc_now())
    answer = drawer.open()
    assert answer["plates"][0]["lines"][0]["grams"] == "12.7"
    assert answer["last_print"]["is_filled_in"]

    drawer.story.file("sleeve-b-25.3mf", three_mf(saved=on(14), infill="25"))
    answer = drawer.open()
    assert answer["plates"][0]["lines"] == []
    assert not answer["last_print"]["is_filled_in"]


def test_print_again_does_not_offer_figures_from_a_two_second_print(drawer: Drawer) -> None:
    drawer.story.file("sleeve-b.stl", stl("round"))
    drawer.scene.add("Black A", 500)
    session = drawer.scene.session
    model_id = drawer.story.model_id
    assert model_id is not None
    attempt_id = uuid4()
    library.record_prints(
        session,
        attempt_id,
        [
            PrintFact(
                attempt_id,
                _revision(session, model_id),
                PrintOutcome.SUCCESS,
                copies=1,
                copies_good=1,
                copies_failed=0,
                finished_at=on(12).at,
                grams=Decimal("12.7"),
                duration_s=2,
            )
        ],
    )

    answer = drawer.open()

    assert answer["last_print"] is None
    assert answer["plates"][0]["lines"] == []
    assert answer["plates"][0]["duration_s"] is None


def _printed(drawer: Drawer, *, finished_at: datetime | None) -> None:
    session = drawer.scene.session
    assert drawer.story.model_id is not None
    library.record_imported_print(
        session,
        ImportedPrint(
            _revision(session, drawer.story.model_id),
            PrintOutcome.SUCCESS,
            finished_at=finished_at,
            material="PETG",
            colour_name="Black",
            grams=Decimal("12.7"),
            copies=1,
            copies_good=1,
        ),
    )
    session.commit()


def _revision(session: Session, model_id: UUID) -> UUID:
    [part] = library.parts_of(session, model_id)
    assert part.best_revision is not None

    return part.best_revision.revision_id


def test_a_model_that_was_never_sliced_is_planned_with_typed_figures(drawer: Drawer) -> None:
    """C28 and C29."""
    drawer.story.file("hub.stl", stl("round"))
    drawer.scene.add("Orange 1", 612, material="PLA")
    drawer.scene.add("Black C", 14)
    answer = drawer.open()
    [plate] = answer["plates"]

    assert (answer["button"], plate["lines"]) == ("plan_a_print", [])
    assert codes(answer) == ["choose_spool", "grams", "print_time"]

    def wish(spool: str) -> dict[str, Any]:
        line = {
            "plate_id": plate["plate_id"],
            "channel": 1,
            "is_typed": True,
            "grams": "24.5",
            "spool_id": drawer.spool(spool),
        }
        time = {"plate_id": plate["plate_id"], "duration_s": 6600}

        return {"lines": [line], "times": [time]}

    short = drawer.open(**wish("Black C"))
    assert codes(short) == ["spool_too_light"]
    assert (short["still_needed"][0]["short_g"], short["lines"][0]["spools"][0]["free_g"]) == (
        "16",
        "14",
    )

    answer = drawer.open(**wish("Orange 1"))
    assert (answer["still_needed"], answer["lines"][0]["need_g"]) == ([], "30")
    assert answer["plates"][0]["lines"][0]["material"] == "PLA"
    added = drawer.add(answer["basis"], **wish("Orange 1"))
    assert added.status_code == 201, added.text

    # The figures stay with the revision.
    [stored] = drawer.open()["plates"]
    assert (stored["lines"][0]["grams"], stored["lines"][0]["grams_from"]) == ("24.5", "entered")


def test_saving_figures_keeps_a_part_and_refuses_when_the_plate_changed(drawer: Drawer) -> None:
    """C30."""
    drawer.story.file("sleeve-b.3mf", three_mf(saved=on(10)))
    drawer.scene.add("Black A", 500)
    shown = drawer.open()
    lines = [
        {"plate_id": drawer.plate_id, "channel": 1, "is_typed": True, "grams": "15"},
        {"plate_id": drawer.plate_id, "channel": 2, "is_typed": True, "colour_name": "White"},
    ]
    saved = drawer.save(shown["figures_basis"], lines=lines)
    assert saved.status_code == 200, saved.text
    assert len(saved.json()["event_ids"]) == 1

    answer = drawer.open()
    assert answer["plates"][0]["state"] == "incomplete"
    assert "grams" in codes(answer)
    assert drawer.save(shown["figures_basis"], lines=lines).json()["code"] == "changed_meanwhile"

    event_id = saved.json()["event_ids"][0]
    undone = drawer.client.post(f"/api/v1/imports/figure-events/{event_id}/undo")
    assert undone.status_code == 200, undone.text
    assert drawer.open()["plates"][0]["state"] is None


def test_wrong_figures_are_refused(drawer: Drawer) -> None:
    drawer.story.file("sleeve-b.3mf", three_mf(grams="13.1"))
    url = f"{API}/{drawer.story.model_id}/print-again"
    line = {"plate_id": drawer.plate_id, "channel": 1, "is_typed": True}

    for wish in (
        {"copies": 0},
        {"copies": 100},
        {"lines": [line | {"grams": "0"}]},
        {"lines": [line | {"grams": "10000"}]},
        {"lines": [line | {"not_used": True}]},
        {"times": [{"plate_id": drawer.plate_id, "duration_s": 0}]},
    ):
        assert drawer.client.post(url, json=wish).status_code == 422, wish

    gone = drawer.client.post(url, json={"plate_ids": [str(uuid4())]})
    assert (gone.status_code, gone.json()["code"]) == (409, "plate_gone")


# --- Another colour or material -------------------------------------------------------------------


def test_another_colour_needs_an_ok_and_figures_of_its_own(drawer: Drawer) -> None:
    """C31."""
    drawer.story.file("sleeve-b.3mf", printable(three_mf(grams="13.1")))
    drawer.scene.add("White", 100)
    drawer.scene.add("Black A", 100)
    line = {"plate_id": drawer.plate_id, "channel": 1, "spool_id": drawer.spool("White")}

    asked = drawer.open(lines=[line])
    [question] = asked["questions"]
    assert (question["kind"], question["is_approved"], question["old_grams"]) == (
        "colour",
        False,
        "13.1",
    )
    assert codes(asked) == ["approve_filament"]

    approved = drawer.open(lines=[line | {"is_approved": True}])
    [plate] = approved["plates"]
    assert (plate["lines"][0]["grams"], plate["duration_s"]) == (None, None)
    assert codes(approved) == ["grams", "print_time"]
    assert approved["files"]["slice_first"][0]["reason"] == "other_filament"

    wish: dict[str, Any] = {
        "lines": [line | {"is_approved": True, "is_typed": True, "grams": "13.3"}],
        "times": [{"plate_id": drawer.plate_id, "duration_s": 3240}],
    }
    answer = drawer.open(**wish)
    assert (answer["still_needed"], answer["lines"][0]["need_g"]) == ([], "18")
    added = drawer.add(answer["basis"], **wish)
    assert added.status_code == 201, added.text

    # Black still has its own figures, and those for white don't have to be typed again.
    assert drawer.open()["plates"][0]["lines"][0]["grams"] == "13.1"
    again = drawer.open(lines=[line | {"is_approved": True}])
    assert (again["plates"][0]["lines"][0]["grams"], again["still_needed"]) == ("13.3", [])


def test_typed_grams_wait_for_the_answer_about_the_colour(drawer: Drawer) -> None:
    """They are never dropped in silence: the owner first says which filament they are for."""
    drawer.story.file("sleeve-b.3mf", printable(three_mf(grams="13.1")))
    drawer.scene.add("White", 100)
    line = {
        "plate_id": drawer.plate_id,
        "channel": 1,
        "spool_id": drawer.spool("White"),
        "is_typed": True,
        "grams": "14",
    }
    answer = drawer.open(lines=[line])
    refused = drawer.save(answer["figures_basis"], lines=[line])
    assert (refused.status_code, refused.json()["code"]) == (409, "approve_filament")

    line["is_approved"] = True
    answer = drawer.open(lines=[line])
    saved = drawer.save(answer["figures_basis"], lines=[line])
    assert saved.json()["plate_ids"] == [drawer.plate_id]


def test_another_material_only_takes_a_sliced_file(drawer: Drawer) -> None:
    """C33."""
    drawer.story.file("sleeve-b.3mf", printable(three_mf(grams="13.1")))
    drawer.scene.add("Orange 1", 500, material="PLA")
    line = {
        "plate_id": drawer.plate_id,
        "channel": 1,
        "spool_id": drawer.spool("Orange 1"),
        "is_approved": True,
        "is_typed": True,
        "grams": "14",
    }
    answer = drawer.open(lines=[line])

    assert answer["questions"][0]["kind"] == "material"
    assert codes(answer) == ["slice_for_material"]
    assert answer["plates"][0]["lines"][0]["grams"] is None
    refused = drawer.save(answer["figures_basis"], lines=[line])
    assert refused.json()["code"] == "slice_for_material"


def test_what_cant_be_printed_says_why(drawer: Drawer) -> None:
    drawer.story.file("sleeve-b.3mf", printable(three_mf(grams="13.1")))
    model_id = drawer.story.model_id
    assert model_id is not None
    library.set_archived(drawer.scene.session, OWNER, model_id, True)
    drawer.scene.session.commit()
    response = drawer.client.post(f"{API}/{model_id}/print-again", json={})

    assert (response.status_code, response.json()["code"]) == (409, "archived")

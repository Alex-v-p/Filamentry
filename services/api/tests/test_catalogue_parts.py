"""Parts, their plates and their prints together, over HTTP (D10): merging by shape, splitting per
plate and saying what is on a plate."""

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER
from filamentry.core.database import unit_of_work
from filamentry.core.errors import ConflictError
from filamentry.imports import service as imports
from filamentry.imports.contracts import PlateRequirement
from filamentry.imports.models import ImportRecord
from filamentry.imports.parsing.types import ParsedFile, ParsedObject, ParsedPlate
from filamentry.library import service as library
from filamentry.printer import service as printer
from tests.test_imports_figures_story import on
from tests.test_imports_figures_support import SETTINGS
from tests.test_imports_support import (
    Importer,
    channel,
    fake_reader,
    importer,
    library_notes,
    project,
)
from tests.test_imports_support import plate as parsed_plate

__all__ = ["fake_reader", "importer", "library_notes"]

pytestmark = pytest.mark.postgres

API = "/api/v1"
type Json = dict[str, Any]


def a_plate(number: str, *objects: str, grams: str | None = "20", name: str = "") -> ParsedPlate:
    return parsed_plate(
        number,
        name or f"Plate {number}",
        objects=objects,
        channels=[channel(grams)] if grams else None,
        has_slice=grams is not None,
        settings=SETTINGS,
    )


def a_project(plates: list[ParsedPlate], shapes: Mapping[str, str]) -> ParsedFile:
    return project(
        *plates,
        objects=tuple(
            ParsedObject(key=key, name=key, fingerprint=shape, mesh_fingerprint=shape)
            for key, shape in shapes.items()
        ),
        saved_at=on(10),
    )


@dataclass
class Parts:
    """A model with several parts from one project file, through the routes."""

    client: TestClient
    factory: sessionmaker[Session]
    importer: Importer
    model_id: UUID | None = None

    def add(self, parsed: ParsedFile, parts: Mapping[str, list[str]]) -> None:
        """``parts``: the objects of each part. An object that isn't named stays unknown."""
        record = self.importer.one("enclosure.3mf", b"enclosure", parsed)
        self.model_id = record.model_id
        body = {"parts": [{"name": name, "object_keys": keys} for name, keys in parts.items()]}
        self.call("PUT", f"/imports/projects/{record.project_id}/parts", body)

    def call(self, method: str, path: str, body: Any = None, *, status: int | None = None) -> Any:
        answer = self.client.request(method, f"{API}{path}", json=body)
        assert answer.status_code == status if status else answer.is_success, answer.text

        return answer.json() if answer.content else None

    @property
    def ids(self) -> dict[str, UUID]:
        assert self.model_id is not None

        with self.factory() as session:
            return {one.name or "": one.part_id for one in library.parts_of(session, self.model_id)}

    @property
    def plates(self) -> dict[str, PlateRequirement]:
        assert self.model_id is not None

        with self.factory() as session:
            found = imports.plates_for_model(session, self.model_id)

        return {one.slicer_plate_id: one for one in found}

    def on(self, number: str) -> dict[str, int]:
        plate = self.plates[number]

        with self.factory() as session:
            refs = library.revision_refs(session, [one.revision_id for one in plate.contents])

        return {refs[one.revision_id].part_name or "": one.copies for one in plate.contents}

    def state(self, number: str) -> str | None:
        plate = self.plates[number]

        return plate.state.state.value if plate.state else None

    def version(self, number: str) -> int:
        plates = self.call("GET", f"/imports/models/{self.model_id}/plates")["plates"]

        versions: dict[str, int] = {one["slicer_plate_id"]: one["version"] for one in plates}

        return versions[number]

    def say(self, number: str, **copies: int) -> Any:
        ids = self.ids
        contents = [
            {"part_id": str(ids[name.replace("_", " ")]), "copies": number}
            for name, number in copies.items()
        ]

        return self.call(
            "PUT",
            f"/catalogue/plates/{self.plates[number].plate_id}/contents",
            {"version": self.version(number), "contents": contents},
        )

    def undo(self, event_id: str) -> None:
        self.call("POST", f"/activity/{event_id}/undo")


@pytest.fixture
def parts(client: TestClient, session_factory: sessionmaker[Session], importer: Importer) -> Parts:
    return Parts(client, session_factory, importer)


SHAPES = {"rail 3": "rail", "rail 7": "rail", "rail 7b": "rail", "frame": "frame"}


@pytest.fixture
def rails(parts: Parts) -> Parts:
    """One part on two plates, as an object of its own on each, and a frame."""
    plates = [a_plate("03", "rail 3"), a_plate("07", "rail 7", "rail 7b"), a_plate("04", "frame")]
    keys = ["rail 3", "rail 7", "rail 7b"]
    parts.add(a_project(plates, SHAPES), {"Drive rail": keys, "Frame": ["frame"]})

    return parts


# --- Merging and splitting ------------------------------------------------------------------------


def test_parts_merge_by_their_shape_only(parts: Parts) -> None:
    plates = [a_plate("1", "left"), a_plate("2", "right"), a_plate("3", "frame")]
    shapes = {"left": "rail", "right": "rail", "frame": "frame"}
    parts.add(a_project(plates, shapes), {"Left": ["left"], "Right": ["right"], "Frame": ["frame"]})
    ids = parts.ids
    into = {"into_part_id": str(ids["Left"])}

    refused = parts.call("POST", f"/catalogue/parts/{ids['Frame']}/merge", into, status=409)
    assert refused["code"] == "different_shapes"

    done = parts.call("POST", f"/catalogue/parts/{ids['Right']}/merge", into)
    assert parts.ids.keys() == {"Left", "Frame"}
    assert (parts.on("1"), parts.on("2")) == ({"Left": 1}, {"Left": 1})
    assert parts.state("2") == "current"

    parts.undo(done["event_id"])
    assert parts.on("2") == {"Right": 1}


def test_a_split_gives_each_plate_its_own_part_and_keeps_the_figures(rails: Parts) -> None:
    part_id = rails.ids["Drive rail"]
    done = rails.call("POST", f"/catalogue/parts/{part_id}/split")

    assert rails.ids.keys() == {"Drive rail 03", "Drive rail 07", "Frame"}
    assert (rails.on("03"), rails.on("07")) == ({"Drive rail 03": 1}, {"Drive rail 07": 2})
    assert [rails.state(one) for one in ("03", "07", "04")] == ["current"] * 3

    rails.undo(done["event_id"])
    assert rails.ids.keys() == {"Drive rail", "Frame"}
    assert (rails.on("03"), rails.on("07")) == ({"Drive rail": 1}, {"Drive rail": 2})
    assert [rails.state(one) for one in ("03", "07", "04")] == ["current"] * 3


def test_a_part_is_split_only_before_its_first_print(rails: Parts) -> None:
    ids = rails.ids
    refused = rails.call("POST", f"/catalogue/parts/{ids['Frame']}/split", status=409)
    assert refused["code"] == "one_plate"

    # It still prints: that counts too.
    body = {"plate_id": str(rails.plates["03"].plate_id), "status": "started"}
    rails.call("POST", "/printer/attempts", body)
    refused = rails.call("POST", f"/catalogue/parts/{ids['Drive rail']}/split", status=409)
    assert refused["code"] == "already_printed"


def test_plates_that_share_an_object_of_the_file_stay_one_part(parts: Parts) -> None:
    plates = [a_plate("1", "rail"), a_plate("2", "rail"), a_plate("3", "frame")]
    parsed = a_project(plates, {"rail": "rail", "frame": "frame"})
    parts.add(parsed, {"Rail": ["rail"], "Frame": ["frame"]})
    refused = parts.call("POST", f"/catalogue/parts/{parts.ids['Rail']}/split", status=409)

    assert refused["code"] == "same_object"
    assert parts.on("2") == {"Rail": 1}


def test_edit_parts_saves_the_whole_form(rails: Parts) -> None:
    rows = [
        {"id": str(part_id), "name": name.upper(), "quantity": 9, "kind": "needed"}
        for name, part_id in rails.ids.items()
    ]
    path = f"/catalogue/models/{rails.model_id}/parts"
    done = rails.call("PUT", path, {"parts": rows})
    assert rails.ids.keys() == {"DRIVE RAIL", "FRAME"}
    assert rails.call("PUT", path, {"parts": rows})["event_id"] is None

    rails.undo(done["event_id"])
    assert rails.ids.keys() == {"Drive rail", "Frame"}


# --- What is on a plate ---------------------------------------------------------------------------


def test_other_contents_make_the_figures_of_that_plate_old(rails: Parts) -> None:
    """Criterion 32: 3 rails in place of 2, also on a plate from a file."""
    said = rails.say("07", Drive_rail=3)
    assert rails.on("07") == {"Drive rail": 3}
    assert (rails.state("07"), rails.state("03")) == ("old", "current")

    rails.undo(said["event_id"])
    assert (rails.on("07"), rails.state("07")) == ({"Drive rail": 2}, "current")


def test_another_part_can_join_the_plate(rails: Parts) -> None:
    said = rails.say("07", Drive_rail=2, Frame=1)
    assert rails.on("07") == {"Drive rail": 2, "Frame": 1}
    assert rails.state("07") == "old"
    assert rails.say("07", Drive_rail=2, Frame=1)["event_id"] is None

    rails.undo(said["event_id"])
    assert (rails.on("07"), rails.state("07")) == ({"Drive rail": 2}, "current")


def test_filling_in_what_nobody_knew_is_no_change(parts: Parts, client: TestClient) -> None:
    plates = [a_plate("1", "frame"), a_plate("2", "what")]
    parts.add(a_project(plates, {"frame": "frame", "what": "odd"}), {"Frame": ["frame"]})
    before = parts.state("2")
    assert parts.on("2") == {}

    parts.say("2", Frame=1)
    assert parts.on("2") == {"Frame": 1}
    assert parts.plates["2"].unassigned_objects == ()
    assert parts.state("2") == before


# --- A print of which nobody knew the contents ----------------------------------------------------


@pytest.fixture
def unknown(parts: Parts) -> Parts:
    plates = [a_plate("1", "frame"), a_plate("2", "what")]
    parts.add(a_project(plates, {"frame": "frame", "what": "odd"}), {"Frame": ["frame"]})

    return parts


def _print(parts: Parts, result: str) -> Json:
    body = {"plate_id": str(parts.plates["2"].plate_id), "result": result}
    logged: Json = parts.call("POST", "/printer/attempts", body)
    assert not logged["contents_known"]

    return logged


def _good(parts: Parts, attempt: Json) -> Json:
    found: Json = parts.call("GET", f"/printer/attempts/{attempt['id']}")

    return found


def test_a_confirmed_print_gets_the_contents_and_asks_how_many(unknown: Parts) -> None:
    """Criteria 33 and 43."""
    attempt = _print(unknown, "good")
    said = unknown.say("2", Frame=2)
    [asked] = said["to_count"]
    [piece] = asked["pieces"]
    assert (asked["attempt_id"], asked["result"]) == (attempt["id"], "good")
    assert (piece["copies"], piece["proposed_good"]) == (2, 2)

    # Until the owner says it, the number is unknown.
    now = _good(unknown, attempt)
    assert now["contents_known"]
    assert [one["good"] for one in now["contents"]] == [None]

    path = f"/printer/attempts/{attempt['id']}/good-pieces"
    count = {"revision_id": piece["revision_id"], "good": 0}
    saved = unknown.call("PUT", path, {"version": asked["version"], "contents": [count]})
    assert saved["owner_result"] == "failed"

    count["good"] = 1
    saved = unknown.call("PUT", path, {"version": saved["version"], "contents": [count]})
    assert saved["owner_result"] == "partly_good"


@pytest.mark.parametrize(("result", "proposed"), [("failed", 0), ("cancelled", 0)])
def test_what_the_field_starts_with(unknown: Parts, result: str, proposed: int) -> None:
    attempt = _print(unknown, result)
    [asked] = unknown.say("2", Frame=2)["to_count"]
    assert asked["pieces"][0]["proposed_good"] == proposed

    count = {"revision_id": asked["pieces"][0]["revision_id"], "good": 1}
    saved = unknown.call(
        "PUT",
        f"/printer/attempts/{attempt['id']}/good-pieces",
        {"version": asked["version"], "contents": [count]},
    )
    assert saved["owner_result"] == {"failed": "partly_good", "cancelled": "cancelled"}[result]


def test_undoing_it_makes_the_print_unknown_again(unknown: Parts) -> None:
    attempt = _print(unknown, "good")
    said = unknown.say("2", Frame=1)
    unknown.call("POST", "/printer/undo", {"undo_id": said["prints_undo_id"]})
    unknown.undo(said["event_id"])

    assert not _good(unknown, attempt)["contents_known"]
    assert unknown.on("2") == {}


def test_a_print_with_known_contents_never_changes(rails: Parts) -> None:
    body = {"plate_id": str(rails.plates["07"].plate_id), "result": "good"}
    attempt = rails.call("POST", "/printer/attempts", body)
    said = rails.say("07", Drive_rail=1)

    assert (said["to_count"], said["prints_undo_id"]) == ([], None)
    assert [one["copies"] for one in _good(rails, attempt)["contents"]] == [2]


def test_one_failed_later(rails: Parts, session_factory: sessionmaker[Session]) -> None:
    [content] = rails.plates["07"].contents
    revision_id = content.revision_id
    good = {"revision_id": str(revision_id), "good": 2, "failed": 0}
    plate_id = str(rails.plates["07"].plate_id)
    body = {"plate_id": plate_id, "result": "good", "contents": [good]}
    attempt = rails.call("POST", "/printer/attempts", body)
    attempt_id = UUID(attempt["id"])

    with unit_of_work(session_factory) as session:
        marked = printer.mark_failed_later(session, OWNER, attempt_id, revision_id, 1)
        assert activity.get_event(session, marked.event_id).target_id == attempt_id

    now = _good(rails, attempt)
    assert (now["contents"][0]["good"], now["contents"][0]["failed"]) == (1, 1)
    assert now["owner_result"] == "partly_good"

    with pytest.raises(ConflictError), unit_of_work(session_factory) as session:
        printer.mark_failed_later(session, OWNER, attempt_id, revision_id, 2)

    rails.call("POST", "/printer/undo", {"undo_id": str(marked.undo_id)})
    assert _good(rails, attempt)["contents"][0]["good"] == 2


# --- What a file proposes -------------------------------------------------------------------------


def test_the_proposal_says_where_a_purpose_came_from(importer: Importer) -> None:
    plates = [
        a_plate("1", "Frame"),
        a_plate("2", "Clip test"),
        a_plate("3", "Nut holder", name="Optional nut holder"),
    ]
    parsed = a_project(plates, {"Frame": "a", "Clip test": "b", "Nut holder": "c"})
    record = importer.one("enclosure.3mf", b"enclosure", parsed)
    proposed = {one["name"]: (one["kind"], one["kind_from"]) for one in record.question["parts"]}

    assert proposed == {
        "Frame": ("needed", None),
        "Clip test": ("test", "part_name"),
        "Nut holder": ("optional", "plate_name"),
    }


# --- A piece that nobody recognised, and the plate of a file --------------------------------------


def test_a_piece_with_the_name_of_a_part_is_hinted_at(parts: Parts) -> None:
    plates = [a_plate("1", "frame"), a_plate("2", "Frame_2", "what")]
    shapes = {"frame": "frame", "Frame_2": "other", "what": "odd"}
    parts.add(a_project(plates, shapes), {"Frame": ["frame"]})
    found = parts.call("GET", f"/imports/plates/{parts.plates['2'].plate_id}/object-hints")
    by_key = {one["object_key"]: one for one in found}

    assert by_key["what"]["part_id"] is None
    assert by_key["Frame_2"]["difference_mm"] is None


def test_a_piece_of_almost_the_same_size_says_the_difference(parts: Parts) -> None:
    parsed = a_project([a_plate("1", "rail"), a_plate("2", "what")], {"rail": "r", "what": "w"})
    lengths = {"rail": Decimal(100), "what": Decimal(102)}
    sized = tuple(
        one.model_copy(
            update={"size_x": lengths[one.key], "size_y": Decimal(20), "size_z": Decimal(10)}
        )
        for one in parsed.objects
    )
    parts.add(parsed.model_copy(update={"objects": sized}), {"Rail": ["rail"]})
    [hint] = parts.call("GET", f"/imports/plates/{parts.plates['2'].plate_id}/object-hints")

    assert (hint["part_id"], hint["reason"]) == (str(parts.ids["Rail"]), "almost_same_size")
    assert (hint["side"], Decimal(hint["difference_mm"])) == ("longest", Decimal(2))


def test_which_plate_in_the_file_has_these_parts(rails: Parts) -> None:
    """Criterion 41, on the project's own file."""
    ids = rails.ids
    with rails.factory() as session:
        record_id = session.scalars(select(ImportRecord.id)).one()

    def ask(part: str, copies: int) -> Json:
        contents = [{"part_id": str(ids[part]), "copies": copies}]
        answer: Json = rails.call(
            "POST", f"/imports/records/{record_id}/which-plate", {"contents": contents}
        )

        return answer

    assert ask("Drive rail", 2)["only"] == "07"
    assert ask("Frame", 1)["only"] == "04"
    missing = ask("Drive rail", 3)
    assert (missing["only"], missing["none_matches"]) == (None, True)
    assert [one["total_grams"] or one["channels"][0]["grams"] for one in missing["choices"]] == [
        "20"
    ] * 3

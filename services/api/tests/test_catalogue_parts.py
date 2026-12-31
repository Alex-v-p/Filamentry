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
from filamentry.imports.contracts import ImportTarget, ImportTargetKind, PlateRequirement
from filamentry.imports.models import ImportRecord
from filamentry.imports.parsing.types import (
    FileContainer,
    ImportKind,
    ParsedFile,
    ParsedObject,
    ParsedPlate,
)
from filamentry.library import service as library
from filamentry.library.contracts import NewRevision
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


def a_sliced_file(plates: list[ParsedPlate]) -> ParsedFile:
    """It names its objects, without their shapes, so it is never the project of a plate."""
    return a_project(plates, {}).model_copy(
        update={"kind": ImportKind.SLICED_EXPORT, "container": FileContainer.SLICED_3MF}
    )


@dataclass
class Parts:
    """A model with several parts from one project file, through the routes."""

    client: TestClient
    factory: sessionmaker[Session]
    importer: Importer
    model_id: UUID | None = None

    project_id: UUID | None = None

    def add(
        self, parsed: ParsedFile, parts: Mapping[str, list[str]], name: str = "enclosure.3mf"
    ) -> None:
        """``parts``: the objects of each part. An object that isn't named stays unknown."""
        record = self.importer.one(name, b"enclosure", parsed)
        self.model_id = record.model_id
        self.project_id = record.project_id
        self.link(parts)

    def link(self, parts: Mapping[str, list[str]]) -> None:
        body = {"parts": [{"name": name, "object_keys": keys} for name, keys in parts.items()]}
        self.call("PUT", f"/imports/projects/{self.project_id}/parts", body)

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

    def unknown_on(self, number: str) -> list[str]:
        return list(self.plates[number].unassigned_objects)

    def state(self, number: str) -> str | None:
        plate = self.plates[number]

        return plate.state.state.value if plate.state else None

    def version(self, number: str) -> int:
        plates = self.call("GET", f"/imports/models/{self.model_id}/plates")["plates"]

        versions: dict[str, int] = {one["slicer_plate_id"]: one["version"] for one in plates}

        return versions[number]

    def say(self, number: str, **copies: int) -> Any:
        return self._say(number, copies, dismiss_unassigned=False)

    def dismiss_unknown(self, number: str, **copies: int) -> Any:
        return self._say(number, copies, dismiss_unassigned=True)

    def _say(self, number: str, copies: dict[str, int], *, dismiss_unassigned: bool) -> Any:
        ids = self.ids
        contents = [
            {"part_id": str(ids[name.replace("_", " ")]), "copies": number}
            for name, number in copies.items()
        ]

        return self.call(
            "PUT",
            f"/catalogue/plates/{self.plates[number].plate_id}/contents",
            {
                "version": self.version(number),
                "contents": contents,
                **({"dismiss_unassigned": True} if dismiss_unassigned else {}),
            },
        )

    def type_figures(self, number: str) -> None:
        channels = [{"channel": 1, "material": "PETG", "colour_hex": "#111111", "grams": "21"}]
        body = {"channels": channels, "total_grams": "21", "duration_s": 3600}
        self.call("POST", f"/imports/plates/{self.plates[number].plate_id}/estimates", body)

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


@pytest.mark.parametrize("was_said", [None, {"Right": 2}, {"Left": 1, "Right": 1}])
def test_the_plate_of_a_merged_part_can_still_be_changed(
    parts: Parts, was_said: dict[str, int] | None
) -> None:
    plates = [a_plate("1", "left"), a_plate("2", "right"), a_plate("3", "frame")]
    shapes = {"left": "rail", "right": "rail", "frame": "frame"}
    parts.add(a_project(plates, shapes), {"Left": ["left"], "Right": ["right"], "Frame": ["frame"]})

    if was_said:
        parts.say("2", **was_said)

    copies = sum((was_said or {"Right": 1}).values())
    before = parts.state("2")
    ids = parts.ids
    into = {"into_part_id": str(ids["Left"])}
    parts.call("POST", f"/catalogue/parts/{ids['Right']}/merge", into)

    # The page finds the part of a plate by the revisions it lists.
    on_plate = parts.call("GET", f"/imports/models/{parts.model_id}/plates")["plates"]
    contents = next(one["contents"] for one in on_plate if one["slicer_plate_id"] == "2")
    detail = parts.call("GET", f"/library/models/{parts.model_id}")
    [left] = [one for one in detail["parts"] if one["name"] == "Left"]
    listed = {one["id"] for one in left["revisions"]}
    assert {one["revision_id"] for one in contents} <= listed
    assert sum(one["copies"] for one in contents) == copies

    # The same number again is no change, so the figures stay as they are.
    assert parts.say("2", Left=copies)["event_id"] is None
    assert parts.state("2") == before

    parts.say("2", Left=copies + 1)
    assert parts.on("2") == {"Left": copies + 1}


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


@pytest.mark.xfail(
    strict=True, reason="Issue 1: a link of an object is about all plates (figure_catch_up.py)"
)
def test_a_part_splits_also_when_its_plates_share_an_object(parts: Parts) -> None:
    """D10 only refuses a part that was printed, or that is on one plate."""
    plates = [a_plate("1", "rail"), a_plate("2", "rail"), a_plate("3", "frame")]
    parsed = a_project(plates, {"rail": "rail", "frame": "frame"})
    parts.add(parsed, {"Rail": ["rail"], "Frame": ["frame"]})
    parts.call("POST", f"/catalogue/parts/{parts.ids['Rail']}/split")

    assert (parts.on("1"), parts.on("2")) == ({"Rail 1": 1}, {"Rail 2": 1})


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


def test_a_removed_part_can_stay_on_its_plate(parts: Parts) -> None:
    """W8-16."""
    shapes = {"rail": "rail", "clip": "clip", "frame": "frame"}
    plates = [a_plate("1", "rail", "clip"), a_plate("2", "frame")]
    names = {"Rail": ["rail"], "Clip": ["clip"], "Frame": ["frame"]}
    parts.add(a_project(plates, shapes), names)
    clip_id = parts.ids["Clip"]
    rail_id = parts.ids["Rail"]

    with parts.factory() as session:
        refs = library.revision_refs(
            session, [one.revision_id for one in parts.plates["1"].contents]
        )

    clip = next(one for one, ref in refs.items() if ref.part_id == clip_id)
    rows = [
        {"id": str(part_id), "name": name, "quantity": 1, "kind": "needed"}
        | {"is_removed": name == "Clip"}
        for name, part_id in parts.ids.items()
    ]
    parts.call("PUT", f"/catalogue/models/{parts.model_id}/parts", {"parts": rows})

    def say(number: str, *contents: dict[str, Any], status: int | None = None) -> Any:
        path = f"/catalogue/plates/{parts.plates[number].plate_id}/contents"
        body = {"version": parts.version(number), "contents": contents}

        return parts.call("PUT", path, body, status=status)

    kept = {"revision_id": str(clip), "copies": 1}
    said = say("1", {"part_id": str(rail_id), "copies": 3}, kept)
    assert parts.on("1") == {"Rail": 3, "Clip": 1}

    say("1", {"part_id": str(rail_id), "copies": 3}, {**kept, "copies": 2})
    assert parts.on("1") == {"Rail": 3, "Clip": 2}
    assert said["event_id"] is not None

    # A plate that doesn't have it can't get it.
    frame = {"part_id": str(parts.ids["Frame"]), "copies": 1}
    say("2", frame, {"part_id": str(clip_id), "copies": 1}, status=422)
    assert say("2", frame, kept, status=409)["code"] == "line_gone"

    say("1", {"part_id": str(rail_id), "copies": 3})
    assert parts.on("1") == {"Rail": 3}


def test_the_plate_holds_the_revision_in_use_so_saving_it_moves_none(
    rails: Parts, session_factory: sessionmaker[Session]
) -> None:
    """D3 E9: the plate follows when a revision comes into use, so what is saved unchanged under
    "Change what is on this plate" can't be another revision than the one it holds."""
    part_id = rails.ids["Drive rail"]
    [first] = rails.plates["07"].contents

    def assert_held(revision_id: UUID) -> None:
        [held] = rails.plates["07"].contents
        assert held.revision_id == revision_id
        assert rails.say("07", Drive_rail=2)["event_id"] is None
        assert rails.plates["07"].contents == (held,)

    with unit_of_work(session_factory) as session:
        second = library.add_revision(session, OWNER, NewRevision(part_id, "2"))

    assert_held(second)

    with unit_of_work(session_factory) as session:
        library.set_preferred(session, OWNER, first.revision_id, True)

    assert_held(first.revision_id)


def test_every_plate_of_the_model_has_its_figures_on_the_page(rails: Parts) -> None:
    rails.say("07", Drive_rail=3)
    path = f"/imports/models/{rails.model_id}/plate-figures"
    plates = {one["number"]: one for one in rails.call("GET", path)["plates"]}

    assert plates.keys() == {"03", "07", "04"}
    assert plates["04"]["figures"]["summary"]["state"] == "current"
    assert plates["07"]["figures"]["summary"]["state"] == "old"

    # The answer about the waste comes back, so that a later change keeps it.
    figures = {
        "channels": [{"channel": 1, "material": "PETG", "colour_hex": "#111111", "grams": "21"}],
        "duration_s": 3600,
        "grams_include_waste": True,
    }
    rails.call("POST", f"/imports/plates/{plates['04']['plate_id']}/estimates", figures)
    plates = {one["number"]: one for one in rails.call("GET", path)["plates"]}
    assert plates["04"]["figures"]["grams_include_waste"] is True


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
    assert parts.unknown_on("2") == []
    assert parts.state("2") == before


@pytest.fixture(params=["project", "sliced"])
def partly(request: pytest.FixtureRequest, parts: Parts) -> Parts:
    """Plate 2 holds a frame and a piece that nobody recognised, in both kinds of files."""
    plates = [a_plate("1", "frame", "clip"), a_plate("2", "frame", "what")]
    known = {"Frame": ["frame"], "Clip": ["clip"]}

    if request.param == "project":
        shapes = {"frame": "frame", "clip": "clip", "what": "odd"}
        parts.add(a_project(plates, shapes), known)
    else:
        parts.add(a_sliced_file(plates), known, "enclosure.gcode.3mf")

    assert parts.unknown_on("2") == ["what"]

    return parts


@pytest.mark.parametrize("rest", [{"Frame": 1, "Clip": 1}, {"Frame": 2}])
def test_filling_in_the_unknown_rest_is_no_change(partly: Parts, rest: dict[str, int]) -> None:
    before = partly.state("2")
    said = partly.say("2", **rest)
    assert (partly.on("2"), partly.state("2")) == (rest, "current")
    assert partly.unknown_on("2") == []

    partly.undo(said["event_id"])
    assert (partly.on("2"), partly.state("2")) == ({"Frame": 1}, before)
    assert partly.unknown_on("2") == ["what"]


def test_figures_that_come_later_keep_what_was_said(partly: Parts) -> None:
    partly.say("2", Frame=1, Clip=1)
    partly.type_figures("2")

    assert partly.on("2") == {"Frame": 1, "Clip": 1}
    assert partly.unknown_on("2") == []
    assert partly.state("2") == "current"
    assert _print(partly, "good", is_known=True)["contents_known"]


@pytest.mark.parametrize("rest", [{"Frame": 1, "Clip": 1}, {"Frame": 1}])
def test_another_slice_keeps_what_was_said(partly: Parts, rest: dict[str, int]) -> None:
    (partly.dismiss_unknown if rest == {"Frame": 1} else partly.say)("2", **rest)
    plates = [a_plate("1", "frame", "clip", grams="22"), a_plate("2", "frame", "what", grams="22")]
    record = partly.importer.one(
        "enclosure.gcode.3mf",
        b"sliced again",
        a_sliced_file(plates),
        ImportTarget(ImportTargetKind.MODEL, model_id=partly.model_id),
    )
    assert record.project_id == partly.project_id

    assert (partly.on("2"), partly.unknown_on("2")) == (rest, [])
    assert _print(partly, "good", is_known=True)["contents_known"]


def _save_project_again(parts: Parts, *on_plate_2: str, shape_of_what: str = "odd") -> None:
    """The slicer saves the same project later, with another setting."""
    plates = [
        one.model_copy(update={"settings": {**one.settings, "infill": "35"}})
        for one in (a_plate("1", "frame", "clip"), a_plate("2", *on_plate_2))
    ]
    shapes = {"frame": "frame", "clip": "clip", "what": shape_of_what, "more": "more"}
    here = {name for one in plates for name in (entry.key for entry in one.objects)}
    parsed = a_project(plates, {key: shape for key, shape in shapes.items() if key in here})
    record = parts.importer.one(
        "enclosure.3mf",
        f"saved again {on_plate_2} {shape_of_what}".encode(),
        parsed.model_copy(update={"saved_at": on(12)}),
        ImportTarget(ImportTargetKind.MODEL, model_id=parts.model_id),
    )
    assert record.project_id == parts.project_id


@pytest.fixture
def partly_from_project(parts: Parts) -> Parts:
    plates = [a_plate("1", "frame", "clip"), a_plate("2", "frame", "what")]
    shapes = {"frame": "frame", "clip": "clip", "what": "odd"}
    parts.add(a_project(plates, shapes), {"Frame": ["frame"], "Clip": ["clip"]})

    return parts


@pytest.mark.parametrize(
    "said", [{"Frame": 1, "Clip": 1}, {"Frame": 2}, {"Frame": 1, "Clip": 2}, {"Frame": 1}]
)
def test_the_project_saved_again_keeps_what_was_said(
    partly_from_project: Parts, said: dict[str, int]
) -> None:
    parts = partly_from_project
    answer = (parts.dismiss_unknown if said == {"Frame": 1} else parts.say)("2", **said)
    _save_project_again(parts, "frame", "what")

    assert (parts.on("2"), parts.unknown_on("2"), parts.state("2")) == (said, [], "current")
    attempt = _print(parts, "good", is_known=True)
    assert sorted(one["copies"] for one in attempt["contents"]) == sorted(said.values())

    parts.undo(answer["event_id"])
    assert (parts.on("2"), parts.unknown_on("2")) == ({"Frame": 1}, ["what"])


@pytest.mark.parametrize("first", [{"Frame": 1, "Clip": 1}, {"Frame": 2}])
def test_the_project_saved_again_keeps_the_last_thing_said(
    partly_from_project: Parts, first: dict[str, int]
) -> None:
    parts = partly_from_project
    parts.say("2", **first)
    parts.say("2", Frame=1)
    _save_project_again(parts, "frame", "what")

    assert (parts.on("2"), parts.unknown_on("2")) == ({"Frame": 1}, [])


@pytest.mark.parametrize("said", [{"Frame": 1, "Clip": 1}, {"Frame": 1, "Clip": 2}, {"Frame": 1}])
@pytest.mark.parametrize(
    ("on_plate", "shape", "unknown"),
    [
        (("frame", "what", "more"), "odd", ["more", "what"]),
        (("frame", "what"), "another", ["what"]),
    ],
)
def test_another_piece_in_the_project_is_asked_about_again(
    partly_from_project: Parts,
    said: dict[str, int],
    on_plate: tuple[str, ...],
    shape: str,
    unknown: list[str],
) -> None:
    parts = partly_from_project
    (parts.dismiss_unknown if said == {"Frame": 1} else parts.say)("2", **said)
    _save_project_again(parts, *on_plate, shape_of_what=shape)

    assert (parts.on("2"), parts.unknown_on("2")) == ({"Frame": 1}, unknown)
    _print(parts, "good")


def test_figures_that_come_later_keep_what_was_all_unknown(unknown: Parts) -> None:
    unknown.say("2", Frame=1)
    unknown.type_figures("2")

    assert (unknown.on("2"), unknown.unknown_on("2")) == ({"Frame": 1}, [])
    _print(unknown, "good", is_known=True)


def test_unchanged_two_named_pieces_do_not_silently_discard_the_third(parts: Parts) -> None:
    plates = [a_plate("2", "frame", "clip", "what")]
    parts.add(
        a_project(plates, {"frame": "frame", "clip": "clip", "what": "odd"}),
        {"Frame": ["frame"], "Clip": ["clip"]},
    )
    before = parts.plates["2"]
    attempt = _print(parts, "good")
    said = parts.say("2", Frame=1, Clip=1)
    assert said["event_id"] is None and not said["to_count"]
    assert parts.unknown_on("2") == ["what"]
    assert parts.plates["2"].total_grams == before.total_grams
    assert parts.on("2") == {"Frame": 1, "Clip": 1}
    after = _good(parts, attempt)
    assert not after["contents_known"]
    for field in ("contents", "usage_lines", "started_at", "ended_by", "version"):
        assert after[field] == attempt[field]


def test_saying_that_the_unknown_piece_is_nothing_can_be_undone(partly: Parts) -> None:
    said = partly.dismiss_unknown("2", Frame=1)
    assert partly.unknown_on("2") == []

    partly.undo(said["event_id"])
    assert partly.on("2") == {"Frame": 1}
    assert partly.unknown_on("2") == ["what"]


def test_a_piece_that_is_nothing_stays_that(parts: Parts) -> None:
    plates = [a_plate("1", "frame"), a_plate("2", "frame", "what")]
    parts.add(a_project(plates, {"frame": "frame", "what": "odd"}), {"Frame": ["frame"]})
    parts.dismiss_unknown("2", Frame=1)
    parts.type_figures("2")

    assert parts.unknown_on("2") == []


def test_one_unknown_object_can_be_two_pieces(parts: Parts) -> None:
    plates = [a_plate("1", "frame", "clip"), a_plate("2", "frame", "what")]
    shapes = {"frame": "frame", "clip": "clip", "what": "odd"}
    parts.add(a_project(plates, shapes), {"Frame": ["frame"], "Clip": ["clip"]})
    parts.say("2", Frame=1, Clip=2)

    assert parts.on("2") == {"Frame": 1, "Clip": 2}
    assert parts.state("2") == "current"


# --- A print of which nobody knew the contents ----------------------------------------------------


@pytest.fixture(params=["project", "sliced"])
def unknown(request: pytest.FixtureRequest, parts: Parts) -> Parts:
    plates = [a_plate("1", "frame"), a_plate("2", "what")]

    if request.param == "project":
        shapes = {"frame": "frame", "what": "odd"}
        parts.add(a_project(plates, shapes), {"Frame": ["frame"]})
    else:
        parts.add(a_sliced_file(plates), {"Frame": ["frame"]}, "enclosure.gcode.3mf")

    return parts


def _print(parts: Parts, result: str, *, is_known: bool = False) -> Json:
    body = {"plate_id": str(parts.plates["2"].plate_id), "result": result}
    logged: Json = parts.call("POST", "/printer/attempts", body)
    assert logged["contents_known"] is is_known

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
    assert unknown.unknown_on("2") == ["what"]

    # Neither does a print from after the undo hold "nothing".
    _print(unknown, "good")


# --- One piece named after its plate was printed --------------------------------------------------


@pytest.fixture
def pieces(parts: Parts) -> Parts:
    """Plate 2 holds two pieces that nobody recognised."""
    plates = [a_plate("1", "frame"), a_plate("2", "hook", "knob")]
    shapes = {"frame": "frame", "hook": "hook", "knob": "knob"}
    parts.add(a_project(plates, shapes), {"Frame": ["frame"]})

    return parts


def _name_piece(parts: Parts, name: str) -> Json:
    with parts.factory() as session:
        [part] = [
            one
            for one in library.parts_of(session, parts.model_id or UUID(int=0))
            if one.name == name
        ]

    assert part.best_revision is not None
    body = {"revision_id": str(part.best_revision.revision_id), "copies": 1}
    plate_id = parts.plates["2"].plate_id
    found: Json = parts.call("POST", f"/catalogue/plates/{plate_id}/named-piece", body)

    return found


def test_pieces_that_are_named_one_after_the_other(pieces: Parts) -> None:
    attempt = _print(pieces, "good")
    pieces.link({"Hook": ["hook"]})
    first = _name_piece(pieces, "Hook")
    [asked] = first["to_count"]
    assert [one["proposed_good"] for one in asked["pieces"]] == [1]

    now = _good(pieces, attempt)
    assert ([one["copies"] for one in now["contents"]], now["contents_known"]) == ([1], False)

    # The same again, as from another tab.
    again = _name_piece(pieces, "Hook")
    assert again["prints_undo_id"] is None
    assert _good(pieces, attempt)["version"] == now["version"]

    pieces.link({"Knob": ["knob"]})
    _name_piece(pieces, "Knob")
    now = _good(pieces, attempt)
    assert ([one["copies"] for one in now["contents"]], now["contents_known"]) == ([1, 1], True)
    assert _name_piece(pieces, "Knob")["prints_undo_id"] is None


def test_a_piece_that_was_skipped_keeps_the_print_unknown(pieces: Parts) -> None:
    attempt = _print(pieces, "good")
    pieces.link({"Hook": ["hook"]})
    pieces.link({"Knob": ["knob"]})
    said = _name_piece(pieces, "Knob")

    assert said["still_unknown"] == [attempt["id"]]
    assert not _good(pieces, attempt)["contents_known"]

    # Everything on the plate fills it in after all.
    assert pieces.say("2", Hook=1, Knob=1)["still_unknown"] == []
    assert _good(pieces, attempt)["contents_known"]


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
        on_plate = f"part_id={ids[part]}&copies={copies}"
        answer: Json = rails.call("GET", f"/imports/records/{record_id}/which-plate?{on_plate}")

        return answer

    assert ask("Drive rail", 2)["only"] == "07"
    assert ask("Frame", 1)["only"] == "04"
    missing = ask("Drive rail", 3)
    assert (missing["only"], missing["none_matches"]) == (None, True)
    assert [one["total_grams"] or one["channels"][0]["grams"] for one in missing["choices"]] == [
        "20"
    ] * 3

"""Acceptance criteria of docs/design/D3.md that need more than one file or one step."""

from datetime import timedelta
from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import select

from filamentry.imports import figure_unit_reading
from filamentry.imports import service as imports
from filamentry.imports.figure_unit_reading import ShapeInUnit
from filamentry.imports.models import ImportRecord
from filamentry.imports.parsing.types import (
    FileContainer,
    ImportKind,
    ParsedFile,
    ParsedObject,
    ParseProblem,
)
from filamentry.library import service as library
from filamentry.library.contracts import SizeMm, SizeOrigin
from filamentry.library.models import FileFacts, Revision
from tests.test_imports_drafts_routes import TWO_PARTS, a_gcode, a_project, a_sliced_3mf
from tests.test_imports_drafts_rules import gcode, one_part
from tests.test_imports_drafts_support import API, Incoming, fake_reader, incoming
from tests.test_imports_support import channel, described, export, plate

__all__ = ["fake_reader", "incoming"]
pytestmark = pytest.mark.postgres

# Plate 06 holds two parts, and four plates print the same rail: 11 parts on 12 plates.
ENCLOSURE = (
    {"left": ("left", "s-left")},
    {"right": ("right", "s-right")},
    {"rail*2": ("rail", "s-rail")},
    {"rear": ("rear", "s-rear")},
    {"sleeve": ("sleeve", "s-sleeve")},
    {"hood": ("hood", "s-hood"), "grille": ("grille", "s-grille")},
    {"rail*2": ("rail", "s-rail")},
    {"rail*2": ("rail", "s-rail")},
    {"rail*2": ("rail", "s-rail")},
    {"foot": ("foot", "s-foot"), "clip": ("clip", "s-clip")},
    {"door": ("door", "s-door")},
    {"holder": ("holder", "s-holder")},
)
GRAMS = ["92.55"] * 11 + ["92.52"]


def _enclosure() -> ParsedFile:
    parsed = described(*ENCLOSURE, shape="nas")
    numbered = tuple(
        one.model_copy(update={"slicer_plate_id": f"{number:02}", "name": f"Plate {number:02}"})
        for number, one in enumerate(parsed.plates, start=1)
    )

    return parsed.model_copy(update={"plates": numbered})


def _sliced_enclosure() -> ParsedFile:
    return export(
        *(
            plate(
                one.slicer_plate_id,
                one.name,
                grams=grams,
                seconds=24200,
                has_slice=True,
                objects=[entry.key for entry in one.objects for _ in range(entry.copies)],
            )
            for one, grams in zip(_enclosure().plates, GRAMS, strict=True)
        ),
        container=FileContainer.SLICED_3MF,
    )


def test_5_the_enclosure_with_its_sliced_file_is_one_import(incoming: Incoming) -> None:
    first, _ = incoming.drop(
        {"nas-enclosure.3mf": _enclosure(), "nas-enclosure.gcode.3mf": _sliced_enclosure()}
    )
    page = incoming.get(first)
    plates = page["review"]["plates"]
    figures = [one["after"] for one in plates]

    imports = incoming.client.get(f"{API}/files").json()
    assert imports["total"] == 1
    [row] = imports["items"]
    assert row["found"]["plates"] == 12
    assert row["found"]["plates_without_grams"] == 0
    assert row["found"]["known_grams"] == "1110.57"
    assert page["review"]["waiting_for"] == ["parts"]
    assert len(page["review"]["parts"]) == 11
    assert [one["number"] for one in plates] == [f"{number:02}" for number in range(1, 13)]
    assert sum(Decimal(one["total_grams"]) for one in figures) == Decimal("1110.57")
    assert sum(one["duration_s"] for one in figures) == 80 * 3600 + 40 * 60

    rail = next(one for one in page["review"]["parts"] if one["name"] == "rail")
    assert (rail["quantity"], len(rail["object_keys"])) == (8, 1)


def _renamed(parsed: ParsedFile) -> ParsedFile:
    """Other names for the objects; the shapes, plates and settings are the same."""
    objects = tuple(one.model_copy(update={"name": f"{one.name} copy"}) for one in parsed.objects)

    return parsed.model_copy(update={"objects": objects, "authoring_tool": "OrcaSlicer 9.9"})


@pytest.mark.parametrize(("infill", "changed"), [("15", []), ("25", ["2"])])
def test_20_only_what_counts_is_a_change(
    incoming: Incoming, infill: str, changed: list[str]
) -> None:
    first = a_project("15", plates=2, grams="20")
    model_id = incoming.new_model("rail.3mf", first, parts=TWO_PARTS)
    again = _renamed(a_project("15", plates=2))
    plates = (
        again.plates[0],
        again.plates[1].model_copy(
            update={"settings": {**again.plates[1].settings, "infill": infill}}
        ),
    )
    page = incoming.one("rail-2.3mf", again.model_copy(update={"plates": plates}))
    page = incoming.say(page, belongs_to=page["next_question"]["suggested"])
    outcomes = page["review"]["plates"]

    assert page["review"]["revisions"] == []
    assert [one["number"] for one in outcomes if one["before"] != one["after"]] == changed
    incoming.added(page)
    states = {n: one["state"]["state"] for n, one in incoming.plates(model_id).items()}
    assert [number for number, state in states.items() if state == "old"] == changed


def test_31_one_part_never_goes_through_the_parts_step(incoming: Incoming) -> None:
    knob = incoming.one("drawer-knob.stl", one_part().model_copy(update={"plates": ()}))
    pair = incoming.one("pyramid-pair.3mf", a_project(None, plates=2))

    assert (knob["review"]["parts"], knob["review"]["waiting_for"]) == ([], [])
    assert (len(pair["review"]["parts"]), pair["review"]["waiting_for"]) == (2, ["parts"])


def test_36_the_plates_without_a_file_stay_unknown(incoming: Incoming) -> None:
    """Three .gcode files for 12 plates, two of them clear. The third is left out."""
    names = ("nas-enclosure plate 3.gcode", "nas-enclosure plate 5.gcode", "nas-enclosure x.gcode")
    ids = incoming.drop(
        {
            "nas-enclosure.3mf": _enclosure(),
            **{name: gcode(channel(str(n))) for n, name in enumerate(names, start=1)},
        }
    )
    page = incoming.get(ids[0])
    parts = [
        {"name": one["name"].title(), "object_keys": one["object_keys"]}
        for one in page["review"]["parts"]
    ]
    page = incoming.say(page, parts=parts)
    question = page["next_question"]
    assert question["code"] == "plate_per_file"
    assert {one["file_name"]: one["best_guess"] for one in question["files"]} == dict(
        zip(names, ("03", "05", None), strict=True)
    )
    assert not page["review"]["can_save"]

    page = incoming.say(page, files=[{"import_id": ids[3], "role": "leave_out"}])
    plates = incoming.plates(incoming.added(page)["model_id"])
    known = {n: one["total_grams"] for n, one in plates.items() if one["total_grams"] is not None}
    assert (len(plates), known) == (12, {"03": "1", "05": "2"})

    [row] = incoming.client.get(f"{API}/files", params={"status": "added"}).json()["items"]
    assert row["found"]["plates"] == 12
    assert row["found"]["plates_without_grams"] == 10
    assert row["found"]["known_grams"] == "3"


def test_47_a_file_that_is_too_detailed_loses_only_its_shape(incoming: Incoming) -> None:
    terrain = ParsedFile(
        kind=ImportKind.PROJECT,
        container=FileContainer.PROJECT_3MF,
        problems=(ParseProblem(code="too_complex_to_preview", message="Too detailed."),),
        objects=(ParsedObject(key="terrain", name="terrain"),),
        plates=(plate("1", "Plate 1", grams="212.40", seconds=50700, objects=["terrain"]),),
    )
    page = incoming.one("terrain.3mf", terrain)

    assert (page["status"], page["next_question"]) == ("ready", None)
    [only] = incoming.plates(incoming.added(page)["model_id"]).values()
    assert Decimal(only["total_grams"]) == Decimal("212.4")
    assert (only["duration_s"], only["state"]["state"]) == (50700, "current")


def test_59_a_late_first_try_adds_nothing_twice(incoming: Incoming) -> None:
    """The page looked its save up by the key, and heard that nobody had seen it."""
    page = incoming.one("sleeve.3mf", one_part())
    key = str(uuid4())
    seen = incoming.client.post(f"/api/v1/system/saves/{key}/outcome")
    assert seen.json()["state"] == "closed", seen.text

    late = incoming.add(page, headers={"Idempotency-Key": key})
    assert late.status_code == 409
    assert incoming.library_rows()["library_models"] == 0

    incoming.added(page)
    assert incoming.library_rows()["library_models"] == 1


# --- A new version halfway ------------------------------------------------------------------------


def _parts(incoming: Incoming, model_id: str) -> dict[str, Any]:
    model = incoming.client.get(f"/api/v1/library/models/{model_id}").json()

    return {part["name"]: part for part in model["parts"]}


def test_t22_a_revision_that_fits_stays_in_use_until_another_is_chosen(
    incoming: Incoming,
) -> None:
    """T22.1 and T22.3, and criterion 7."""
    first = a_project("15", plates=2, grams="20")
    model_id = incoming.new_model("rail.3mf", first, parts=TWO_PARTS)
    before = _parts(incoming, model_id)
    [known] = before["Rail"]["revisions"]
    fits = incoming.client.post(
        f"/api/v1/library/revisions/{known['id']}/fit",
        json={"verdict": "fit_confirmed"},
        headers=incoming.key(),
    )
    assert fits.status_code == 201, fits.text

    changed = a_project("15", plates=2)
    rail, hood = changed.objects
    other = rail.model_copy(update={"fingerprint": "wider", "mesh_fingerprint": "wider"})
    page = incoming.one("rail-2.3mf", changed.model_copy(update={"objects": (other, hood)}))
    page = incoming.say(page, belongs_to=page["next_question"]["suggested"])
    [revision] = page["review"]["revisions"]
    assert (revision["is_in_use"], revision["in_use_label"]) == (False, known["label"])

    [new_id] = incoming.added(page)["revision_ids"]
    states = {n: one["state"]["state"] for n, one in incoming.plates(model_id).items()}
    assert states == {"1": "current", "2": "current"}
    assert len(_parts(incoming, model_id)["Hood"]["revisions"]) == 1

    incoming.client.put(
        f"/api/v1/library/revisions/{new_id}/preferred",
        json={"preferred": True},
        headers=incoming.key(),
    )
    states = {n: one["state"]["state"] for n, one in incoming.plates(model_id).items()}
    assert states == {"1": "old", "2": "current"}


# --- The unit of an STL ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("unit", "sides"),
    [
        # 25 x 27 x 18 in the file.
        ("mm", (Decimal(25), Decimal(27), Decimal(18))),
        ("inch", (Decimal(635), Decimal("685.8"), Decimal("457.2"))),
        ("m", (Decimal(25_000), Decimal(27_000), Decimal(18_000))),
    ],
)
def test_the_owner_says_in_which_unit_an_stl_is(
    incoming: Incoming, unit: str, sides: tuple[Decimal, Decimal, Decimal]
) -> None:
    parsed = one_part().model_copy(update={"plates": ()})
    assert parsed.geometry is not None
    without_unit = parsed.geometry.model_copy(update={"unit": None})
    page = incoming.one("knob.stl", parsed.model_copy(update={"geometry": without_unit}))
    incoming.added(incoming.say(page, unit=unit))

    with incoming.factory() as session:
        [facts] = session.scalars(select(FileFacts)).all()
        [revision] = session.scalars(select(Revision)).all()
        size = library.size_of(revision, facts)

    # What the file says stays as it is, also its numbers.
    assert (facts.unit, facts.size_x) == (None, Decimal(25))
    assert (size.value, size.origin) == (SizeMm(*sides), SizeOrigin.SET_BY_YOU)


def _stl(shape: str = "shape-sleeve") -> ParsedFile:
    parsed = one_part(shape)
    assert parsed.geometry is not None
    geometry = parsed.geometry.model_copy(update={"unit": None})

    return parsed.model_copy(update={"plates": (), "geometry": geometry})


def test_the_same_shape_again_keeps_the_unit_that_the_owner_gave_before(incoming: Incoming) -> None:
    incoming.new_model("knob.stl", _stl(), unit="inch")
    page = incoming.one("export.stl", _stl())
    incoming.added(incoming.say(page, belongs_to=page["next_question"]["suggested"], unit="m"))

    with incoming.factory() as session:
        [revision] = session.scalars(select(Revision)).all()

    assert revision.unit_choice == "inch"


def test_the_figures_hear_that_a_unit_changed(
    incoming: Incoming, monkeypatch: pytest.MonkeyPatch
) -> None:
    """E23, from the form of the revision, and from its undo."""
    model_id = incoming.new_model("knob.stl", _stl())
    [known] = incoming.plates(model_id).values()
    typed = incoming.client.post(
        f"{API}/plates/{known['plate_id']}/estimates",
        json={"channels": [{"channel": 1, "grams": "3"}], "duration_s": 60},
        headers=incoming.key(),
    )
    assert typed.status_code == 201, typed.text
    [before] = incoming.plates(model_id).values()
    assert before["state"] is not None

    # The message right after adding it is gone, and with it the undo.
    with incoming.factory() as session, session.begin():
        [revision] = session.scalars(select(Revision)).all()
        [record] = session.scalars(select(ImportRecord)).all()
        assert record.added_at is not None
        record.added_at -= timedelta(minutes=1)

    monkeypatch.setattr(
        figure_unit_reading,
        "read_in_unit",
        lambda *_, **__: ShapeInUnit(fingerprint="in inches", matches=()),
    )

    def shape_now() -> tuple[str, ...]:
        with incoming.factory() as session:
            return imports.shapes_of(session, [revision.id])[revision.id].fingerprints

    assert shape_now() == ("shape-sleeve",)
    saved = incoming.client.put(
        f"/api/v1/library/revisions/{revision.id}/unit",
        json={"version": revision.version, "choice": "inch"},
        headers=incoming.key(),
    )
    assert saved.status_code == 200, saved.text
    # It is read in the background, and the page shows the state from before until then.
    assert shape_now() == ("shape-sleeve",)
    incoming.read()
    assert shape_now() == ("in inches",)

    undone = incoming.client.post(
        f"/api/v1/library/undo/{saved.json()['event_id']}", headers=incoming.key()
    )
    assert undone.status_code == 200, undone.text
    incoming.read()
    assert shape_now() == ("shape-sleeve",)
    [after] = incoming.plates(model_id).values()
    # Typed figures keep their state (D3, chain 103).
    assert (after["state"], after["total_grams"]) == (before["state"], before["total_grams"])


# --- A model that goes while a page offers it -----------------------------------------------------


def test_a_model_that_was_deleted_meanwhile_is_gone(incoming: Incoming) -> None:
    model_id = incoming.new_model("sleeve.3mf", one_part())
    page = incoming.one("export.3mf", one_part())
    page = incoming.say(page, belongs_to=page["next_question"]["suggested"])
    archived = incoming.client.post(
        "/api/v1/catalogue/archive",
        json={"model_ids": [model_id], "archived": True},
        headers=incoming.key(),
    )
    assert archived.status_code == 200, archived.text
    deleted = incoming.client.delete(f"/api/v1/catalogue/models/{model_id}", headers=incoming.key())
    assert deleted.status_code == 200, deleted.text

    assert incoming.get(page["id"])["review"]["problem_code"] == "model_gone"
    refused = incoming.add(page)
    assert (refused.status_code, refused.json()["code"]) == (409, "model_gone")


# --- Figures for another filament -----------------------------------------------------------------


@pytest.mark.parametrize("sliced", [a_gcode, a_sliced_3mf])
def test_a_file_for_another_filament_stands_beside(incoming: Incoming, sliced: Any) -> None:
    """Chain 81: the plate is PETG, the form was opened for PLA."""
    model_id = incoming.new_model("rail.3mf", a_project("15", grams="20"))
    plate_id = incoming.plates(model_id)["1"]["plate_id"]
    draft = incoming.client.post(
        f"{API}/model-drafts",
        json={
            "model_id": model_id,
            "purpose": "attach",
            "plate_id": plate_id,
            "for_filament": [{"material": "PLA", "colour_name": "Black"}],
        },
        headers=incoming.key(),
    ).json()
    url = f"{API}/model-drafts/{draft['id']}"
    in_pla = sliced("15", grams="21")
    [only] = in_pla.plates
    lines = tuple(one.model_copy(update={"material": "PLA"}) for one in only.channels)
    filaments = tuple(one.model_copy(update={"material": "PLA"}) for one in only.filaments)
    only = only.model_copy(update={"channels": lines, "filaments": filaments})
    name = "rail.gcode" if sliced is a_gcode else "rail.gcode.3mf"
    upload = f"{API}/uploads/model-drafts/{draft['id']}"
    incoming.send(name, in_pla.model_copy(update={"plates": (only,)}), url=upload)
    incoming.read()
    draft = incoming.client.get(url).json()
    [outcome] = draft["outcomes"]

    assert outcome["for_filaments"] == [{"material": "PLA", "colour_name": "Black"}]
    assert draft["can_save"], draft
    saved = incoming.client.post(
        f"{url}/save",
        json={"version": draft["version"], "outcome_key": draft["outcome_key"]},
        headers=incoming.key(),
    )
    assert saved.status_code == 200, saved.text
    # The plate itself keeps its own figures.
    [after] = incoming.plates(model_id).values()
    assert (after["total_grams"], after["state"]["state"]) == ("20", "current")
    assert [one["for_filaments"] for one in after["beside"]] == [
        [{"material": "PLA", "colour_name": "Black"}]
    ]

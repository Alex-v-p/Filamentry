"""Criterion 38 through the routes: other infill, infill that one side doesn't name, and infill that
neither names, for the ways in which a file from a computer or phone joins a plate.

The numbers are the rows of "Every place where figures join a plate" in docs/design/D3.md. The whole
table runs against the rule itself in ``test_imports_figures_route_table.py``. Rows 21 and 22 belong
to the watched folders, row 28 to the printer.
"""

from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

from filamentry.imports.parsing import reader
from filamentry.imports.parsing.types import (
    FileContainer,
    ImportKind,
    ParsedFilament,
    ParsedFile,
    ParsedObject,
    ParsedPlacement,
    ParsedPlate,
    ParsedPlateObject,
)
from tests.test_imports_drafts_support import API, Incoming, fake_reader, incoming
from tests.test_imports_support import channel, later_save, project

__all__ = ["fake_reader", "incoming"]
pytestmark = pytest.mark.postgres

ONE = (Decimal(1),) * 3
DOWN = (Decimal(0), Decimal(0), Decimal(-1))
PETG = ParsedFilament(channel=1, material="PETG", colour_hex="#111111")
SILENT = None
NAMES = ("rail", "hood")


def _settings(infill: str | None) -> dict[str, str]:
    return {"walls": "3", **({} if infill is None else {"infill": infill})}


def _plate(number: int, infill: str | None, grams: str | None, *, with_shape: bool) -> ParsedPlate:
    placed = ParsedPlateObject(
        key=NAMES[number - 1],
        copies=1,
        placements=(ParsedPlacement(copies=1, scale=ONE, down=DOWN),),
        painted_supports="none",
        painted_colours="none",
        height_profile="none",
        settings={},
    )

    return ParsedPlate(
        slicer_plate_id=str(number),
        name=f"Plate {number}" if with_shape else None,
        objects=(placed,) if with_shape else (),
        has_slice=grams is not None,
        channels=(channel(grams),) if grams else (),
        total_grams=Decimal(grams) if grams else None,
        duration_s=3600 if grams else None,
        settings=_settings(infill),
        filaments=(PETG,),
    )


def _objects(plates: int, shape: str) -> tuple[ParsedObject, ...]:
    return tuple(
        ParsedObject(
            key=name, name=name, fingerprint=f"{shape}-{name}", mesh_fingerprint=f"{shape}-{name}"
        )
        for name in NAMES[:plates]
    )


def a_project(
    infill: str | None, *, plates: int = 1, grams: str | None = None, shape: str = "s"
) -> ParsedFile:
    return project(
        *(_plate(n, infill, grams, with_shape=True) for n in range(1, plates + 1)),
        shape=f"{shape}-{plates}",
        objects=_objects(plates, shape),
        container=FileContainer.PROJECT_3MF,
    )


def a_sliced_3mf(infill: str | None, *, plates: int = 1, grams: str = "20") -> ParsedFile:
    return a_project(infill, plates=plates, grams=grams).model_copy(
        update={"kind": ImportKind.SLICED_EXPORT, "container": FileContainer.SLICED_3MF}
    )


def a_gcode(infill: str | None, grams: str = "20") -> ParsedFile:
    return ParsedFile(
        kind=ImportKind.GCODE,
        container=FileContainer.GCODE,
        plates=(_plate(1, infill, grams, with_shape=False),),
        saved_at=later_save(),
    )


type _Outcome = dict[str, Any]
type _Road = Callable[[Incoming, str | None, str | None], _Outcome]

TWO_PARTS = [{"name": name.title(), "object_keys": [name]} for name in NAMES]


def _first(page: dict[str, Any]) -> _Outcome:
    outcome: _Outcome = page["review"]["plates"][0]

    return outcome


def _saved(incoming: Incoming, page: dict[str, Any]) -> _Outcome:
    """The page showed what is saved: the plate has that state afterwards."""
    outcome = _first(page)
    added = incoming.added(page)
    plate = incoming.plates(added["model_id"])[outcome["number"]]

    if outcome["place"] == "in_use":
        assert plate["state"]["state"] == outcome["verdict"]["state"]

    return outcome


def _pair(sliced: Callable[[str | None], ParsedFile], suffix: str, plates: int = 1) -> _Road:
    def road(incoming: Incoming, here: str | None, there: str | None) -> _Outcome:
        ids = incoming.drop(
            {"rail.3mf": a_project(here, plates=plates), f"rail{suffix}": sliced(there)}
        )
        page = incoming.get(ids[0])
        assert len(page["goes_with"]) == 1

        if plates > 1:
            page = incoming.say(
                page,
                parts=TWO_PARTS,
                files=[{"import_id": page["goes_with"][0]["id"], "role": "plate", "plate": "1"}]
                if suffix == ".gcode"
                else [],
            )

        return _saved(incoming, page)

    return road


def _to_plate(sliced: Callable[[str | None], ParsedFile], suffix: str) -> _Road:
    def road(incoming: Incoming, here: str | None, there: str | None) -> _Outcome:
        model_id = incoming.new_model("rail.3mf", a_project(here))
        plate_id = incoming.plates(model_id)["1"]["plate_id"]
        page = incoming.one(f"rail other{suffix}", sliced(there))
        belongs = {"kind": "plate", "model_id": model_id, "plate_id": plate_id}

        return _saved(incoming, incoming.say(page, belongs_to=belongs))

    return road


def _known_project(incoming: Incoming, here: str | None, there: str | None) -> _Outcome:
    """The project that is here already comes with a new sliced file."""
    model_id = incoming.new_model("rail.3mf", a_project(here, plates=2), parts=TWO_PARTS)
    content = incoming.contents["rail.3mf"]
    drop = uuid4()
    ids = [
        incoming.send(name, parsed, content=data, drop=drop).json()["id"]
        for name, parsed, data in (
            ("rail.3mf", None, content),
            ("rail.gcode.3mf", a_sliced_3mf(there, plates=2), None),
        )
    ]
    incoming.read()
    page = incoming.get(ids[0])
    assert page["next_question"]["code"] == "same_project"

    return _saved(incoming, incoming.say(page, belongs_to=page["next_question"]["suggested"])) | {
        "model_id": model_id
    }


def _same_shape(incoming: Incoming, here: str | None, there: str | None) -> _Outcome:
    """The figures that are here, compared with the project that comes now."""
    incoming.new_model("rail.3mf", a_project(here, grams="20"))
    page = incoming.one("rail-2.3mf", a_project(there))
    assert page["next_question"]["code"] == "same_shape"

    return _saved(incoming, incoming.say(page, belongs_to=page["next_question"]["suggested"]))


def _same_project_again(incoming: Incoming, here: str | None, there: str | None) -> _Outcome:
    model = a_project(here, plates=2, grams="20")
    incoming.new_model("rail.3mf", model, parts=TWO_PARTS)
    page = incoming.one("rail-2.3mf", a_project(there, plates=2))
    assert page["next_question"]["code"] == "same_project"

    return _saved(incoming, incoming.say(page, belongs_to=page["next_question"]["suggested"]))


def _model_page(incoming: Incoming, here: str | None, there: str | None) -> _Outcome:
    model_id = incoming.new_model("rail.3mf", a_project(here))
    draft = incoming.client.post(
        f"{API}/model-drafts",
        json={"model_id": model_id, "purpose": "attach"},
        headers=incoming.key(),
    ).json()
    url = f"{API}/model-drafts/{draft['id']}"
    incoming.send(
        "x.gcode.3mf", a_sliced_3mf(there), url=f"{API}/uploads/model-drafts/{draft['id']}"
    )
    incoming.read()
    draft = incoming.client.get(url).json()
    saved = incoming.client.post(
        f"{url}/save",
        json={"version": draft["version"], "outcome_key": draft["outcome_key"]},
        headers=incoming.key(),
    )
    assert saved.status_code == 200, saved.text
    outcome: _Outcome = draft["outcomes"][0]

    return outcome


WITH_SHAPE: dict[str, _Road] = {
    "2 project with its sliced 3mf": _pair(a_sliced_3mf, ".gcode.3mf"),
    "9 sliced 3mf alone": _to_plate(a_sliced_3mf, ".gcode.3mf"),
    "10 known project, new sliced 3mf": _known_project,
    "11 the same shape": _same_shape,
    "15 same project again": _same_project_again,
    "25 on the model page": _model_page,
}
WITHOUT_SHAPE: dict[str, _Road] = {
    "3 project with a gcode": _pair(a_gcode, ".gcode", plates=2),
    "5 one shape with a gcode": _pair(a_gcode, ".gcode"),
    "7 gcode for a plate": _to_plate(a_gcode, ".gcode"),
}
ROADS = {**WITH_SHAPE, **WITHOUT_SHAPE}


@pytest.mark.parametrize("name", ROADS)
def test_other_infill_makes_figures_old(incoming: Incoming, name: str) -> None:
    outcome = ROADS[name](incoming, "15", "25")

    assert outcome["verdict"]["state"] == "old"
    assert [one["row"] for one in outcome["verdict"]["differences"]] == ["infill"]


@pytest.mark.parametrize("name", ROADS)
def test_infill_on_one_side_only(incoming: Incoming, name: str) -> None:
    outcome = ROADS[name](incoming, "15", SILENT)
    expected = "couldnt_compare" if name in WITH_SHAPE else "not_confirmed"

    assert outcome["verdict"]["state"] == expected
    assert "infill" in outcome["verdict"]["not_checked"]


@pytest.mark.parametrize("name", ROADS)
def test_infill_that_neither_names(incoming: Incoming, name: str) -> None:
    outcome = ROADS[name](incoming, SILENT, SILENT)
    expected = "current" if name in WITH_SHAPE else "not_confirmed"

    assert outcome["verdict"]["state"] == expected
    assert "infill" in outcome["verdict"]["missing_in_both"]


def test_one_plate_of_a_sliced_file_changes_no_other(incoming: Incoming) -> None:
    """Criterion 6."""
    model_id = incoming.new_model(
        "rail.3mf", a_project("15", plates=2, grams="20"), parts=TWO_PARTS
    )
    whole = a_sliced_3mf("15", plates=2, grams="21")
    only_second = whole.model_copy(update={"plates": whole.plates[1:]})
    page = incoming.one("rail.gcode.3mf", only_second)
    page = incoming.say(page, belongs_to=page["next_question"]["suggested"])
    assert [(one["number"], one["place"]) for one in page["review"]["plates"]] == [
        ("1", "kept"),
        ("2", "in_use"),
    ]
    incoming.added(page)
    grams = {n: one["total_grams"] for n, one in incoming.plates(model_id).items()}
    assert grams == {"1": "20", "2": "21"}


# --- With the real reader, on the synthetic archives of the handover ---


@pytest.fixture
def really_read(monkeypatch: pytest.MonkeyPatch, fake_reader: Any) -> None:
    monkeypatch.undo()


@pytest.mark.parametrize(
    ("name", "grams", "seconds"),
    [
        ("unsliced.3mf", [None, None], [None, None]),
        ("partial.3mf", ["12.5", None], [1800, None]),
        ("estimated.3mf", ["12.5", "20"], [1800, 3600]),
    ],
)
def test_the_archives_of_the_handover(
    incoming: Incoming,
    really_read: None,
    handover_fixtures: Path,
    name: str,
    grams: list[str | None],
    seconds: list[int | None],
) -> None:
    """Criteria 1 and 2: unknown stays unknown, in the review and in the library."""
    assert reader.read_file.__module__ == "filamentry.imports.parsing.reader"
    content = (handover_fixtures / "generated" / name).read_bytes()
    sent = incoming.send(name, content=content).json()
    incoming.read()
    page = incoming.get(sent["id"])
    shown = page["review"]["plates"]

    assert [(one["after"] or {}).get("total_grams") for one in shown] == grams
    assert [(one["after"] or {}).get("duration_s") for one in shown] == seconds
    assert page["found"]["plates_without_grams"] == grams.count(None)

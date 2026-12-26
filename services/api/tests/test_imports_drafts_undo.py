""" "Undo" right after a file was added to a model that was there, and when it is refused."""

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import select, text, update

from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.imports import discarding
from filamentry.imports.models import ImportRecord, PlateEvent
from filamentry.imports.parsing.types import FileContainer
from tests.test_imports_drafts_rules import add_enclosure, gcode, kit, one_part
from tests.test_imports_drafts_support import API, Incoming, fake_reader, incoming
from tests.test_imports_support import channel, export, plate

__all__ = ["fake_reader", "incoming"]
pytestmark = pytest.mark.postgres

# Everything that the library and this module know about models, without bookkeeping.
_TABLES = (
    "library_models",
    "library_model_filaments",
    "library_parts",
    "library_revisions",
    "library_fit_records",
    "library_prints",
    "library_model_files",
    "library_removed_files",
    "library_file_holds",
    "library_aliases",
    "library_collection_models",
    "library_source_links",
    "library_related_models",
    "library_tags",
    "library_tag_proposals",
    "library_undo_rows",
    "library_search_words",
    "imports_projects",
    "imports_plates",
    "imports_plate_contents",
    "imports_objects",
    "imports_slices",
    "imports_figures",
    "imports_plate_states",
    "imports_revision_shapes",
)
_IGNORED = {
    "library_search_words": ("id",),
    # The import lets go of its bytes, and holds them again.
    "library_file_holds": ("created_at",),
    # The events that were taken back keep their numbers.
    "imports_plate_states": ("last_number",),
}


def _everything(incoming: Incoming) -> dict[str, list[str]]:
    found = {}

    with incoming.factory() as session:
        for table in _TABLES:
            rows = session.scalars(text(f"SELECT to_jsonb(t)::text FROM {table} t"))  # noqa: S608
            ignored = {"version", "updated_at", *_IGNORED.get(table, ())}
            found[table] = sorted(
                json.dumps(
                    {name: value for name, value in json.loads(row).items() if name not in ignored},
                    sort_keys=True,
                )
                for row in rows
            )
        found["events"] = sorted(
            str(one)
            for one in session.scalars(select(PlateEvent.id).where(PlateEvent.undone_at.is_(None)))
        )

    return found


def _take_back(incoming: Incoming, import_id: str) -> Any:
    return incoming.client.post(f"{API}/files/{import_id}/take-back", headers=incoming.key())


# --- Ways to join a model -------------------------------------------------------------------------


@dataclass(frozen=True)
class Joining:
    """A model, and a page of a file that is about to join it."""

    model_id: str
    page: dict[str, Any]


def _sleeve(incoming: Incoming, grams: str | None = "12") -> str:
    figures = {"channels": (channel(grams),), "duration_s": 3600} if grams else {}
    parsed = one_part()
    [only] = parsed.plates

    return incoming.new_model(
        "sleeve.3mf", parsed.model_copy(update={"plates": (only.model_copy(update=figures),)})
    )


def _a_ticked_gcode(incoming: Incoming) -> Joining:
    model_id = _sleeve(incoming)
    [known] = incoming.plates(model_id).values()
    page = incoming.one("sleeve.gcode", gcode(channel("4.5")))
    belongs = {"kind": "plate", "model_id": model_id, "plate_id": known["plate_id"]}
    page = incoming.say(page, belongs_to=belongs)
    key = page["review"]["plates"][0]["key"]

    return Joining(model_id, incoming.say(page, ticks=[key], use_new_figures=[key]))


def _a_new_plate(incoming: Incoming) -> Joining:
    model_id = _sleeve(incoming)
    page = incoming.one("sleeve.gcode", gcode(channel("4.5")))

    return Joining(
        model_id, incoming.say(page, belongs_to={"kind": "new_plate", "model_id": model_id})
    )


def _a_new_revision(incoming: Incoming) -> Joining:
    model_id = _sleeve(incoming)
    page = incoming.one("sleeve-v2.3mf", one_part("another-shape"))

    return Joining(model_id, incoming.say(page, belongs_to=page["next_question"]["suggested"]))


def _the_same_shape(incoming: Incoming) -> Joining:
    model_id = _sleeve(incoming)
    page = incoming.one("export.3mf", one_part())

    return Joining(model_id, incoming.say(page, belongs_to=page["next_question"]["suggested"]))


def _the_project_again(incoming: Incoming) -> Joining:
    """Another shape for one part, a new part, and a plate of its own for that."""
    model_id = add_enclosure(incoming)
    page = incoming.one("kit.3mf", kit(rail="s-rail", hood="s-hood-2", door="s-door"))
    page = incoming.say(page, belongs_to={"kind": "project", "model_id": model_id})
    new_part = {"object_keys": ["door"], "role": "new_part", "name": "Door"}

    return Joining(model_id, incoming.say(page, shapes=[new_part]))


def _a_known_project_with_its_sliced_file(incoming: Incoming) -> Joining:
    """B84."""
    model_id = add_enclosure(incoming)
    sliced = export(
        *(
            plate(str(n), f"Plate {n}", grams="10", has_slice=True, objects=[name])
            for n, name in enumerate(("rail", "hood"), start=1)
        ),
        container=FileContainer.SLICED_3MF,
    )
    content = incoming.contents["nas-enclosure.3mf"]
    drop = UUID(int=84)
    first = incoming.send("nas-enclosure.3mf", content=content, drop=drop).json()
    incoming.send("nas-enclosure.gcode.3mf", sliced, drop=drop)
    incoming.read()
    page = incoming.get(first["id"])
    assert len(page["goes_with"]) == 1

    return Joining(model_id, incoming.say(page, belongs_to=page["next_question"]["suggested"]))


def _a_project_for_a_plain_stl(incoming: Incoming) -> Joining:
    """The plate that Filamentry made for the STL gets a project."""
    shape = one_part().model_copy(update={"plates": ()})
    model_id = incoming.new_model("sleeve.stl", shape)
    page = incoming.one("sleeve.3mf", one_part())

    return Joining(model_id, incoming.say(page, belongs_to=page["next_question"]["suggested"]))


def _a_second_part(incoming: Incoming) -> Joining:
    """The first part of the model gets its name because of it."""
    model_id = _sleeve(incoming)
    page = incoming.one("set.3mf", kit(sleeve="shape-sleeve", lid="s-lid"))
    page = incoming.say(page, belongs_to={"kind": "new_revision", "model_id": model_id})
    lid = {"object_keys": ["lid"], "role": "new_part", "name": "Lid"}

    return Joining(model_id, incoming.say(page, shapes=[lid]))


def _a_note(incoming: Incoming) -> Joining:
    model_id = _sleeve(incoming)
    page = incoming.one("sleeve.pdf")

    return Joining(model_id, incoming.say(page, belongs_to=page["next_question"]["suggested"]))


WAYS: dict[str, Callable[[Incoming], Joining]] = {
    "a ticked .gcode (B9)": _a_ticked_gcode,
    "a new plate (B32.33)": _a_new_plate,
    "a new revision (B11)": _a_new_revision,
    "the same shape (B98)": _the_same_shape,
    "the project again (B33)": _the_project_again,
    "a known project with its sliced file (B84)": _a_known_project_with_its_sliced_file,
    "a project for a plain STL (B82)": _a_project_for_a_plain_stl,
    "a second part (B86)": _a_second_part,
    "a side file (B88)": _a_note,
}


@pytest.mark.parametrize("way", WAYS)
def test_undo_gives_the_model_back_as_it_was(incoming: Incoming, way: str) -> None:
    joining = WAYS[way](incoming)
    before = _everything(incoming)
    plates = incoming.plates(joining.model_id)
    added = incoming.added(joining.page)

    assert added["model_id"] == joining.model_id
    assert added["undo_until"] is not None
    assert _everything(incoming) != before

    undone = _take_back(incoming, joining.page["id"])
    assert undone.status_code == 200, undone.text
    after = _everything(incoming)

    for table, rows in before.items():
        assert after[table] == rows, table

    shown = incoming.plates(joining.model_id)
    assert {n: (one["total_grams"], one["state"], one["project"]) for n, one in shown.items()} == {
        n: (one["total_grams"], one["state"], one["project"]) for n, one in plates.items()
    }

    # It waits with its answers, and the bytes stayed: adding it again does the same.
    page = undone.json()
    assert page["draft"]["belongs_to"] == joining.page["draft"]["belongs_to"]
    assert page["review"]["outcome_key"] == joining.page["review"]["outcome_key"]
    # A second press changes nothing.
    assert _take_back(incoming, page["id"]).status_code == 200
    assert incoming.added(page)["model_id"] == joining.model_id


def _entries(incoming: Incoming, model_id: str) -> dict[str, dict[str, Any]]:
    """The newest ones about the model, by their ID."""
    answer = incoming.client.get("/api/v1/activity", params={"item_id": model_id, "limit": 50})
    assert answer.status_code == 200, answer.text

    return {one["id"]: one for one in answer.json()["items"]}


@pytest.mark.parametrize("way", WAYS)
def test_what_was_put_back_cannot_be_undone_once_more_from_the_history(
    incoming: Incoming, way: str
) -> None:
    joining = WAYS[way](incoming)
    before = _entries(incoming, joining.model_id)
    incoming.added(joining.page)
    assert _take_back(incoming, joining.page["id"]).status_code == 200
    of_the_file = [
        one for key, one in _entries(incoming, joining.model_id).items() if key not in before
    ]

    assert "import.taken_back" in [one["action"] for one in of_the_file]
    assert [
        one["action"] for one in of_the_file if one["undo"]["availability"] == "possible"
    ] == []


# --- Refused --------------------------------------------------------------------------------------


def _type_figures(incoming: Incoming, model_id: str) -> None:
    [first, *_] = incoming.plates(model_id).values()
    typed = incoming.client.post(
        f"{API}/plates/{first['plate_id']}/estimates",
        json={"channels": [{"channel": 1, "grams": "3"}], "duration_s": 60},
        headers=incoming.key(),
    )
    assert typed.status_code == 201, typed.text


def _save_a_link(incoming: Incoming, model_id: str) -> None:
    saved = incoming.client.post(
        f"/api/v1/library/models/{model_id}/sources",
        json={"url": "https://example.invalid/sleeve"},
        headers=incoming.key(),
    )
    assert saved.status_code < 300, saved.text


@pytest.mark.parametrize("change", [_type_figures, _save_a_link])
def test_undo_is_refused_once_the_model_was_changed(
    incoming: Incoming, change: Callable[[Incoming, str], None]
) -> None:
    joining = _a_new_revision(incoming)
    incoming.added(joining.page)
    change(incoming, joining.model_id)
    before = _everything(incoming)
    refused = _take_back(incoming, joining.page["id"])

    assert (refused.status_code, refused.json()["code"]) == (409, "changed_since_added")
    assert _everything(incoming) == before


def test_looking_at_the_model_is_no_change(incoming: Incoming) -> None:
    joining = _a_new_revision(incoming)
    incoming.added(joining.page)
    model_url = f"/api/v1/library/models/{joining.model_id}"
    assert incoming.client.get(model_url).status_code == 200
    incoming.client.post(f"{model_url}/opened", headers=incoming.key())
    incoming.plates(joining.model_id)

    assert _take_back(incoming, joining.page["id"]).status_code == 200


def test_the_undo_ends_after_a_while(incoming: Incoming) -> None:
    joining = _a_new_revision(incoming)
    incoming.added(joining.page)
    assert incoming.record(joining.page["id"]).added_before is not None

    with unit_of_work(incoming.factory) as session:
        session.execute(
            update(ImportRecord)
            .where(ImportRecord.id == UUID(joining.page["id"]))
            .values(added_at=utc_now() - timedelta(minutes=1))
        )

    discarding.clean_up(incoming.factory)
    assert incoming.record(joining.page["id"]).added_before is None
    late = _take_back(incoming, joining.page["id"])
    assert (late.status_code, late.json()["code"]) == (409, "cannot_be_undone")


# --- A print of it --------------------------------------------------------------------------------


def _print(incoming: Incoming, plate_id: str) -> None:
    """A print that is still going on."""
    logged = incoming.client.post(
        "/api/v1/printer/attempts",
        json={
            "plate_id": plate_id,
            "status": "started",
            "started_at": (utc_now() - timedelta(minutes=5)).isoformat(),
        },
        headers=incoming.key(),
    )
    assert logged.status_code == 201, logged.text


def test_a_new_model_that_is_printing_stays(incoming: Incoming) -> None:
    page = incoming.one("sleeve.3mf", one_part())
    model_id = incoming.added(page)["model_id"]
    _print(incoming, incoming.plates(model_id)["1"]["plate_id"])
    refused = _take_back(incoming, page["id"])

    assert (refused.status_code, refused.json()["code"]) == (409, "changed_since_added")
    assert incoming.library_rows()["library_models"] == 1


def test_a_print_only_stands_in_the_way_of_what_the_file_added(incoming: Incoming) -> None:
    """The print of a plate that stays doesn't care."""
    joining = _a_new_plate(incoming)
    incoming.added(joining.page)
    plates = incoming.plates(joining.model_id)
    _print(incoming, plates["1"]["plate_id"])
    assert _take_back(incoming, joining.page["id"]).status_code == 200

    page = incoming.get(joining.page["id"])
    incoming.added(page)
    _print(incoming, incoming.plates(joining.model_id)["2"]["plate_id"])
    refused = _take_back(incoming, page["id"])
    assert (refused.status_code, refused.json()["code"]) == (409, "changed_since_added")


# --- The list -------------------------------------------------------------------------------------


def test_undo_brings_a_row_back_that_was_taken_out_of_the_list(incoming: Incoming) -> None:
    page = incoming.one("comb.3mf", one_part())
    incoming.added(page)
    incoming.client.post(f"{API}/files/discard", json={"ids": [page["id"]]}, headers=incoming.key())
    assert incoming.client.get(f"{API}/files").json()["total"] == 0
    undone = _take_back(incoming, page["id"])

    assert (undone.status_code, undone.json()["status"]) == (200, "ready")
    assert incoming.client.get(f"{API}/files").json()["total"] == 1

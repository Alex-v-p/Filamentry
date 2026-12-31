"""Adding compares again: with what was added since the page opened, and the files with it."""

import threading
from typing import Any

import pytest

from filamentry.imports import adding
from tests.test_imports_drafts_rules import gcode, one_part
from tests.test_imports_drafts_support import API, Incoming, fake_reader, incoming
from tests.test_imports_support import channel

__all__ = ["fake_reader", "incoming"]
pytestmark = pytest.mark.postgres


def test_a_file_that_was_added_since_is_asked_about(incoming: Incoming) -> None:
    """Two exports of one design wait. Neither page has a question."""
    first = incoming.one("sleeve.3mf", one_part())
    second = incoming.one("export.3mf", one_part())
    assert (first["next_question"], second["next_question"]) == (None, None)

    model_id = incoming.added(first)["model_id"]
    late = incoming.add(second)

    assert (late.status_code, late.json()["code"]) == (409, "outcome_changed")
    assert incoming.library_rows()["library_models"] == 1

    page = incoming.get(second["id"])
    assert page["next_question"]["code"] == "same_shape"
    # The page of now, but without an answer.
    unanswered = incoming.add(page)
    assert (unanswered.status_code, unanswered.json()["code"]) == (409, "answer_needed")
    page = incoming.say(page, belongs_to=page["next_question"]["suggested"])
    assert incoming.added(page)["model_id"] == model_id


def test_the_owner_can_still_make_a_separate_model(incoming: Incoming) -> None:
    incoming.added(incoming.one("sleeve.3mf", one_part()))
    page = incoming.one("export.3mf", one_part())
    page = incoming.say(page, belongs_to={"kind": "new_model"})
    incoming.added(page)

    assert incoming.library_rows()["library_models"] == 2


def test_two_devices_add_two_files_of_one_design_at_once(
    incoming: Incoming, monkeypatch: pytest.MonkeyPatch
) -> None:
    pages = [incoming.one(name, one_part()) for name in ("sleeve.3mf", "export.3mf")]
    both_are_here = threading.Barrier(2, timeout=30)
    alone = adding.one_at_a_time

    def together(session: Any) -> None:
        both_are_here.wait()
        alone(session)

    monkeypatch.setattr(adding, "one_at_a_time", together)
    answers: list[Any] = []
    devices = [
        threading.Thread(target=lambda page=page: answers.append(incoming.add(page)))
        for page in pages
    ]

    for device in devices:
        device.start()

    for device in devices:
        device.join(timeout=60)

    assert sorted(one.status_code for one in answers) == [200, 409]
    assert incoming.library_rows()["library_models"] == 1


def test_nothing_is_added_while_a_file_that_goes_along_is_read(incoming: Incoming) -> None:
    page = incoming.one("door-sign.stl", one_part().model_copy(update={"plates": ()}))
    url = f"{API}/uploads/files/{page['id']}/sliced"
    assert incoming.send("door-sign.gcode", gcode(channel("7")), url=url).status_code == 201
    page = incoming.get(page["id"])

    assert not page["review"]["can_save"]
    assert page["review"]["waiting_for"] == ["reading"]
    early = incoming.add(page)
    assert (early.status_code, early.json()["code"]) == (409, "being_read")

    # Left out, nobody waits for it.
    [partner] = page["goes_with"]
    without = incoming.say(page, left_out_files=[partner["id"]])
    assert without["review"]["can_save"]
    incoming.say(without, left_out_files=[])

    incoming.read()
    model_id = incoming.added(incoming.get(page["id"]))["model_id"]
    assert incoming.plates(model_id)["1"]["total_grams"] == "7"
    assert incoming.client.get(f"{API}/files").json()["total"] == 1


# --- What a draft may hold ------------------------------------------------------------------------

NUL = "a\u0000"
SOME_ID = "00000000-0000-0000-0000-000000000001"


@pytest.mark.parametrize(
    "changes",
    [
        {"ticks": [NUL]},
        {"use_new_figures": [NUL]},
        {"keep_figures": [NUL]},
        {"ticks": ["1"] * 501},
        {"ticks": ["1" * 201]},
        {"files": [{"import_id": SOME_ID, "role": "plate", "plate": NUL}]},
        {"files": [{"import_id": SOME_ID, "role": "leave_out", "sliced_plate": NUL}]},
        {"shapes": [{"object_keys": [NUL], "role": "leave_out"}]},
        {"parts": [{"name": "Rail", "object_keys": [NUL]}]},
        {"estimates": [{"plate": NUL}]},
        {"estimates": [{"plate": "1", "not_used": [0]}]},
        {"left_out_files": [SOME_ID] * 201},
    ],
)
def test_a_draft_holds_only_what_can_be_stored(incoming: Incoming, changes: dict[str, Any]) -> None:
    page = incoming.one("comb.3mf", one_part())
    answer = incoming.client.patch(
        f"{API}/files/{page['id']}/draft",
        json={"version": page["version"], "changes": changes},
        headers=incoming.key(),
    )

    assert answer.status_code == 422, answer.text


def test_the_other_texts_are_refused_too(incoming: Incoming) -> None:
    page = incoming.one("comb.3mf", one_part())
    added = incoming.client.post(
        f"{API}/files/{page['id']}/add",
        json={"version": page["version"], "outcome_key": NUL},
        headers=incoming.key(),
    )
    form = incoming.client.post(
        f"{API}/model-drafts",
        json={"model_id": SOME_ID, "purpose": "attach", "for_filament": [{"material": NUL}]},
        headers=incoming.key(),
    )

    assert (added.status_code, form.status_code) == (422, 422)

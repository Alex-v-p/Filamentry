"""What the result form is filled with, what saving it would do, and what comes with it."""

from io import BytesIO
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import func, select
from sqlalchemy.pool import QueuePool

from filamentry.activity import service as activity
from filamentry.activity.contracts import ActivityFilter
from filamentry.core.database import get_engine
from filamentry.core.idempotency import IdempotencyRecord
from filamentry.imports.parsing import reader
from filamentry.library import service as library
from filamentry.printer.config import get_printer_settings
from filamentry.printer.models import Attempt, UndoStep
from filamentry.spools import service as spools
from tests.filament_scene import at
from tests.test_printer_results_support import ATTEMPTS, Workshop, key, workshop

pytestmark = pytest.mark.postgres
__all__ = ["workshop"]

PHOTOS = "/api/v1/printer/uploads/print-photos"
PNG = b"\x89PNG\r\n\x1a\n"


@pytest.fixture
def printed(workshop: Workshop) -> UUID:
    workshop.model("Tests", "Clip", "Sleeve")
    plate = workshop.plate("Tests", "01", "21.54", "Clip", "Sleeve")

    return workshop.observed("Plate 01", started="19:45", ended="21:54", plate_id=plate)


# --- The form -------------------------------------------------------------------------------------


def test_the_form_of_a_finished_print_has_its_current_estimate(
    workshop: Workshop, printed: UUID
) -> None:
    form = workshop.form(printed)

    [line] = form["lines"]
    assert (form["said"], form["end"]["is_seen"]) == ("finished", True)
    assert (line["spool"]["label"], line["channel"]) == ("Black A", 1)
    assert (line["suggested_g"], line["origin"], line["before_g"]) == ("21.54", "typed", "183")
    assert [(part["part_name"], part["asks_fit"]) for part in form["parts"]] == [
        ("Clip", False),
        ("Sleeve", False),
    ]
    assert (form["saved"], form["proposal"], form["same_print"]) == (None, None, None)


def test_a_form_that_is_older_than_a_swap_saves_nothing(workshop: Workshop, printed: UUID) -> None:
    basis = workshop.form(printed)["basis"]
    workshop.swap(1, "Black C", "20:30")
    before = workshop.everything()

    refused = workshop.send(
        printed,
        "confirm",
        result="good",
        basis=basis,
        lines=[workshop.line("Black A", "21.54")],
    ).json()

    assert refused["code"] == "form_changed"
    lines = refused["context"]["form"]["lines"]
    assert [one["spool"]["label"] for one in lines] == ["Black A", "Black C"]
    assert workshop.everything() == before


def test_another_print_on_the_spool_is_no_reason_to_ask_again(
    workshop: Workshop, printed: UUID
) -> None:
    clip = workshop.observed("Clip", started="18:00", ended="18:30")
    basis = workshop.form(printed)["basis"]
    workshop.confirm(clip, lines=[workshop.line("Black A", "4")])

    saved = workshop.confirm(printed, basis=basis, lines=[workshop.line("Black A", "21.54")])

    assert saved["owner_result"] == "good"
    assert str(workshop.net("Black A")) == "157.460"


def test_the_form_of_a_print_that_is_being_logged_writes_nothing(workshop: Workshop) -> None:
    workshop.model("Hook")
    plate = workshop.plate("Hook", "01", "6")
    before = workshop.everything()

    form = workshop.client.post(
        f"{ATTEMPTS}/draft-form",
        json={
            "result": "good",
            "plate_id": str(plate),
            "started_at": at("19:00").isoformat(),
            "ended_at": at("20:00").isoformat(),
        },
    ).json()
    empty = workshop.client.post(f"{ATTEMPTS}/draft-form", json={"result": "good"}).json()

    # The one spool in a slot that is black PETG.
    [line] = form["lines"]
    assert (line["spool"]["label"], line["suggested_g"]) == ("Black A", "6")
    assert (form["attempt_id"], form["version"], form["said"]) == (None, None, "by_hand")
    assert [one["spool"] for one in empty["lines"]] == [None]
    assert workshop.everything() == before


# --- What saving does -----------------------------------------------------------------------------


def test_a_preview_leaves_no_row_and_says_what_the_save_does(
    workshop: Workshop, printed: UUID
) -> None:
    form: dict[str, Any] = {"result": "good", "lines": [workshop.line("Black A", "21.54")]}
    before = workshop.everything(), _rows(workshop)

    preview = workshop.client.post(
        f"{ATTEMPTS}/{printed}/confirm/preview",
        json={"version": workshop.get(printed)["version"], **form},
    ).json()

    assert (workshop.everything(), _rows(workshop)) == before
    [effect] = preview["spools"]
    assert (effect["before_g"], effect["after_g"], effect["released_g"]) == (
        "183",
        "161.46",
        "27",
    )
    assert preview["is_saved_as"] == "done"

    workshop.confirm(printed, **form)
    free = workshop.free("Black A")
    assert str(free.net_g) == "161.460"
    assert effect["new_plates_g"] == "0" == str(free.new_plates_g)


def _rows(workshop: Workshop) -> list[int | None]:
    with workshop.factory() as session:
        return [
            session.scalar(select(func.count()).select_from(table))
            for table in (Attempt, UndoStep, IdempotencyRecord)
        ]


def test_a_preview_says_that_a_second_record_is_not_counted(workshop: Workshop) -> None:
    observed = workshop.observed("Clip", started="19:00", ended="19:30")
    workshop.confirm(observed, lines=[workshop.line("Black A", "4")])

    preview = workshop.client.post(
        f"{ATTEMPTS}/preview",
        json={
            "result": "good",
            "name": "Clip",
            "started_at": at("19:00").isoformat(),
            "ended_at": at("19:35").isoformat(),
            "lines": [workshop.line("Black A", "4")],
        },
    ).json()

    assert preview["is_saved_as"] == "not_counted"
    assert all(one["before_g"] == one["after_g"] for one in preview["spools"])


# --- Result and pieces ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("chosen", "clip", "sleeve", "saved"),
    [
        ("good", 1, 0, "partly_good"),
        ("failed", 1, 1, "good"),
        ("good", 0, 0, "failed"),
        ("cancelled", 1, 0, "cancelled"),
    ],
)
def test_the_result_follows_the_pieces(
    workshop: Workshop, printed: UUID, chosen: str, clip: int, sleeve: int, saved: str
) -> None:
    contents = [
        {"revision_id": str(workshop.revisions[part]), "good": good, "failed": 1 - good}
        for part, good in (("Clip", clip), ("Sleeve", sleeve))
    ]

    assert workshop.confirm(printed, chosen, contents=contents)["owner_result"] == saved
    # Cancelled is never counted as failed, and a good piece still counts.
    assert workshop.good_pieces("Tests") == clip + sleeve


def test_partly_good_needs_a_good_and_a_failed_piece(workshop: Workshop, printed: UUID) -> None:
    refused = workshop.send(printed, "confirm", result="partly_good")

    assert (refused.status_code, refused.json()["code"]) == (422, "choose_parts")


def test_do_not_know_yet_takes_back_what_was_counted(workshop: Workshop) -> None:
    workshop.model("Hook")
    plate = workshop.plate("Hook", "01", "6")
    printed = workshop.observed("Hook", started="19:00", ended="20:00", plate_id=plate)
    revision = str(workshop.revisions["Hook"])
    fits = [{"revision_id": revision, "good": 1, "failed": 0, "fit": "fit_confirmed"}]
    workshop.confirm(printed, contents=fits, lines=[workshop.line("Black A", "6")])
    assert (workshop.good_pieces("Hook"), workshop.fit_of("Hook")) == (1, "fit_confirmed")

    workshop.confirm(printed, "unknown")

    assert (workshop.good_pieces("Hook"), workshop.fit_of("Hook")) == (0, "untested")
    assert workshop.net("Black A") == 177


# --- Later, on every device -----------------------------------------------------------------------


def test_folding_the_form_is_kept_and_changes_nothing_else(
    workshop: Workshop, printed: UUID
) -> None:
    """Criterion 21."""
    before = workshop.get(printed)

    folded = workshop.send(printed, "folded", method="PUT", is_folded=True).json()

    assert (folded["form_is_folded"], folded["version"]) == (True, before["version"])
    assert workshop.get(printed)["form_is_folded"]
    workshop.send(printed, "folded", method="PUT", is_folded=False)
    assert not workshop.get(printed)["form_is_folded"]


# --- A value that wasn't used ---------------------------------------------------------------------


def test_the_value_that_was_not_used_has_its_own_entry(workshop: Workshop, printed: UUID) -> None:
    not_used = [
        {"field": "note", "kept": "Slow", "not_used": "Fast", "was_typed_here": False},
    ]

    workshop.confirm(printed, notes="Slow", not_used=not_used)

    with workshop.factory() as session:
        wanted = ActivityFilter(item_ids=(printed,), actions=("attempt.values_kept",))
        [entry], total = activity.list_events(session, wanted, limit=5)

    assert total == 1
    assert entry.summary.splitlines() == [
        "Kept Slow for note of Plate 01",
        "Not used, from the other device: Fast.",
    ]
    assert entry.undo.reason == "not_offered"


def test_a_value_that_was_not_used_keeps_the_version_when_nothing_else_changed(
    workshop: Workshop, printed: UUID
) -> None:
    saved = workshop.confirm(printed, lines=[workshop.line("Black A", "21.54")])
    not_used = [
        {"field": "note", "kept": "none", "not_used": "Fast", "was_typed_here": True},
        {"field": "Black A", "kept": "21.54 g", "not_used": "20 g", "was_typed_here": True},
    ]

    again = workshop.confirm(printed, not_used=not_used)

    assert again["version"] == saved["version"]


# --- The photo ------------------------------------------------------------------------------------


def _upload(client: TestClient, content: bytes, name: str = "clip.jpg") -> Any:
    return client.post(PHOTOS, files={"photo": (name, BytesIO(content))}, headers=key())


@pytest.mark.parametrize(("kind", "name"), [("JPEG", "clip.jpg"), ("PNG", "clip.png")])
def test_an_attached_photo_keeps_its_original_and_serves_a_clean_preview(
    workshop: Workshop, printed: UUID, kind: str, name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = Image.new("RGB", (40, 20), "orange")
    exif = source.getexif()
    exif[0x8825] = {1: "N"}
    exif[0x0112] = 6
    content = BytesIO()
    source.save(content, kind, exif=exif.tobytes())
    original = content.getvalue()
    uploaded = _upload(workshop.client, original, name).json()
    assert not workshop.get(printed)["has_photo"]

    saved = workshop.confirm(printed, photo={"upload_id": uploaded["id"]})

    assert saved["has_photo"]
    with workshop.factory() as session:
        stored = session.get_one(Attempt, printed).photo_file_id
        assert stored is not None
        assert library.stored_file_path(session, stored).read_bytes() == original

    pool = get_engine().pool
    assert isinstance(pool, QueuePool)
    real_child = reader._run_child

    def run_child(*args: Any) -> object:
        assert pool.checkedout() == 0
        return real_child(*args)

    monkeypatch.setattr(reader, "_run_child", run_child)

    photo = workshop.client.get(f"{ATTEMPTS}/{printed}/photo")
    assert photo.status_code == 200
    with Image.open(BytesIO(photo.content)) as preview:
        assert preview.size == (20, 40)
        assert not preview.getexif()


def test_an_unreadable_heic_stays_attached(workshop: Workshop, printed: UUID) -> None:
    # A phone can send HEIC bytes with a JPG name.
    broken = b"\x00\x00\x00\x18ftypmif1\x00\x00\x00\x00heicsynthetic"
    uploaded = _upload(workshop.client, broken)
    assert uploaded.status_code == 201

    saved = workshop.confirm(printed, photo={"upload_id": uploaded.json()["id"]})

    assert saved["has_photo"]
    preview = workshop.client.get(f"{ATTEMPTS}/{printed}/photo")
    assert (preview.status_code, preview.json()["code"]) == (404, "no_picture")
    assert workshop.get(printed)["has_photo"]


def test_a_discarded_photo_cannot_be_attached(workshop: Workshop, printed: UUID) -> None:
    uploaded = _upload(workshop.client, PNG + b"synthetic").json()
    assert workshop.client.delete(f"{PHOTOS}/{uploaded['id']}", headers=key()).status_code == 204

    refused = workshop.send(
        printed, "confirm", result="good", photo={"upload_id": uploaded["id"]}
    ).json()

    assert refused["code"] == "photo_gone"
    assert workshop.get(printed)["owner_result"] is None


def test_a_photo_of_25_mb_is_taken_and_one_byte_more_is_not(client: TestClient) -> None:
    limit = get_printer_settings().max_photo_bytes
    assert limit == 25 * 1024 * 1024
    largest = PNG + bytes(limit - len(PNG))

    assert _upload(client, largest).status_code == 201
    too_large = _upload(client, largest + b"\0")

    assert (too_large.status_code, too_large.json()["code"]) == (413, "photo_too_large")
    assert "The limit is 25 MB." in too_large.json()["detail"]


@pytest.mark.parametrize(
    ("name", "content"),
    [
        ("clip.webp", b"RIFF\x24\x00\x00\x00WEBPVP8 synthetic"),
        ("clip.png", b"<svg xmlns='http://www.w3.org/2000/svg'/>"),
        ("clip.jpg", b""),
    ],
)
def test_other_files_are_not_photos(client: TestClient, name: str, content: bytes) -> None:
    refused = _upload(client, content, name)

    assert (refused.status_code, refused.json()["code"]) == (422, "photo_not_readable")


# --- Logging --------------------------------------------------------------------------------------


def test_logging_needs_exactly_one_answer_about_how_it_went(workshop: Workshop) -> None:
    for answer in ({}, {"result": "good", "status": "started"}):
        refused = workshop.client.post(ATTEMPTS, json={"name": "Clip", **answer}, headers=key())
        assert (refused.status_code, refused.json()["code"]) == (422, "choose_result")


def test_logged_copies_of_a_part_count(workshop: Workshop) -> None:
    workshop.model("Hook")
    revision = str(workshop.revisions["Hook"])

    logged = workshop.log(
        revision_id=revision,
        copies=3,
        started_at="19:00",
        ended_at="20:00",
        contents=[{"revision_id": revision, "good": 2, "failed": 1}],
        lines=[workshop.line("Black A", "6")],
    )

    assert (logged["label"], logged["owner_result"]) == ("Hook", "partly_good")
    assert workshop.good_pieces("Hook") == 2


def test_logging_is_one_entry_that_names_its_grams(workshop: Workshop) -> None:
    logged = workshop.log(
        name="Desk hook",
        started_at="19:00",
        ended_at="20:00",
        lines=[workshop.line("Black A", "6")],
    )

    with workshop.factory() as session:
        entries, _ = activity.list_events(
            session, ActivityFilter(item_ids=(UUID(logged["id"]),)), limit=5
        )

    [entry] = entries
    assert entry.summary.splitlines() == [
        "Logged the print Desk hook",
        "Good. 6 g of Black A B-01.",
    ]


def test_an_estimate_is_only_booked_as_the_estimate_that_it_is(
    workshop: Workshop, printed: UUID
) -> None:
    """An old form never books a guess as measured or as the slicer's figure."""
    for provenance in ("measured", "slicer"):
        refused = workshop.send(
            printed,
            "confirm",
            result="good",
            lines=[workshop.line("Black A", "20", provenance=provenance)],
        )
        assert refused.json()["code"] == "origin_not_allowed"

    assert workshop.net("Black A") == 183


def test_an_address_that_never_existed(workshop: Workshop) -> None:
    assert workshop.client.get(f"{ATTEMPTS}/{uuid4()}/form").status_code == 404


def test_the_ledger_keeps_the_estimate_that_the_print_started_with(
    workshop: Workshop, printed: UUID
) -> None:
    """D5, criteria 67 to 71: kept from the start, and never replaced by a later one."""
    workshop.confirm(printed, lines=[workshop.line("Black A", "25")])

    with workshop.factory() as session:
        [line] = spools.attempt_usage(session, printed).lines

    assert (str(line.grams), str(line.estimate_g), line.estimate_was_current) == (
        "25.000",
        "21.540",
        True,
    )

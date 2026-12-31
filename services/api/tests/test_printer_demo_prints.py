"""A demo print does everything a print of the owner does, on the sample data (I416, D0 "What is
demo", D6 "Demo and own records")."""

from datetime import datetime
from decimal import Decimal
from uuid import UUID

import pytest

from filamentry.activity.contracts import OWNER
from filamentry.alerts import inbox
from filamentry.alerts.inbox import InboxFilter
from filamentry.core.settings import get_settings
from filamentry.printer import alerting
from filamentry.printer.contracts import AttemptState
from filamentry.printer.models import Attempt
from filamentry.spools import service as spools
from filamentry.spools.administration import NewReading, NewSpool, SpoolDescription
from tests.filament_scene import at
from tests.test_printer_results_support import Workshop, demo_workshop, workshop

pytestmark = pytest.mark.postgres
__all__ = ["demo_workshop", "workshop"]


def add_own_spool(workshop: Workshop) -> None:
    with workshop.factory.begin() as session:
        workshop.spools["Own black"] = spools.add_spool(
            session,
            OWNER,
            NewSpool(
                SpoolDescription("Own black", "PETG", colour_name="Black"),
                NewReading(gross_g=Decimal(700), tare_g=Decimal(200), measured_at=at("08:00")),
            ),
        )


def good(workshop: Workshop, part: str, fit: str | None = None) -> list[dict[str, object]]:
    return [{"revision_id": str(workshop.revisions[part]), "good": 1, "failed": 0, "fit": fit}]


# --- It does everything ---------------------------------------------------------------------------


def test_criteria_8_and_9_a_demo_print_takes_grams_off_sample_spools(
    demo_workshop: Workshop,
) -> None:
    """The label with 9 g of Black A leaves 183 g, and Undo gives it back."""
    demo_workshop.weigh("Black A", 192, "09:00")
    label = demo_workshop.observed(
        "Two-tone label", 1, 2, started="18:01", ended="18:36", state=AttemptState.FAILED
    )

    saved = demo_workshop.confirm(
        label,
        "failed",
        lines=[
            demo_workshop.line("Black A", "9"),
            demo_workshop.line("White", None, channel=2),
        ],
    )

    assert (saved["is_demo"], demo_workshop.net("Black A")) == (True, 183)
    white = demo_workshop.free("White")
    assert (white.net_g == 584, white.is_upper_bound) == (True, True)

    demo_workshop.undo(saved["undo_id"])
    assert demo_workshop.net("Black A") == 192


def test_it_counts_in_the_prints_pieces_and_fit_of_its_sample_model(
    demo_workshop: Workshop,
) -> None:
    demo_workshop.model("Hook")
    plate = demo_workshop.plate("Hook", "01", "6")
    printed = demo_workshop.observed("Hook", started="18:00", ended="19:00", plate_id=plate)
    assert demo_workshop.new_plates("Black A") == [0]

    demo_workshop.confirm(
        printed,
        contents=good(demo_workshop, "Hook", "fit_confirmed"),
        lines=[demo_workshop.line("Black A", "6")],
    )

    assert demo_workshop.net("Black A") == 177
    assert (demo_workshop.good_pieces("Hook"), demo_workshop.fit_of("Hook")) == (
        1,
        "fit_confirmed",
    )


def test_a_demo_print_can_be_merged_and_removed_like_any_other(demo_workshop: Workshop) -> None:
    """Criterion 14: both records are of the recording's time."""
    demo_workshop.model("Clip")
    plate = demo_workshop.plate("Clip", "01", None)
    observed = demo_workshop.observed("Test clip", started="17:00", ended="17:30")
    demo_workshop.reached("18:16")
    logged = demo_workshop.log(
        plate_id=str(plate),
        started_at="17:00",
        ended_at="17:35",
        contents=good(demo_workshop, "Clip"),
        lines=[demo_workshop.line("Black A", "4")],
    )
    assert (logged["is_demo"], logged["merge_candidates"]) == (True, [str(observed)])
    assert demo_workshop.net("Black A") == 179

    demo_workshop.send(logged["id"], "remove")
    assert demo_workshop.net("Black A") == 183
    demo_workshop.send(logged["id"], "put-back")

    demo_workshop.merge(observed, logged["id"])
    assert demo_workshop.net("Black A") == 183
    assert demo_workshop.good_pieces("Clip") == 0


# --- It never touches anything of the owner -------------------------------------------------------


def test_a_demo_print_never_changes_an_own_spool(demo_workshop: Workshop) -> None:
    add_own_spool(demo_workshop)
    printed = demo_workshop.observed("Hook", started="18:00", ended="19:00")
    own = [demo_workshop.line("Own black", "6")]

    refused = demo_workshop.send(printed, "confirm", result="good", lines=own).json()
    assert refused["code"] == "demo_print_own_spool"

    saved = demo_workshop.confirm(printed, lines=[demo_workshop.line("Black A", "6")])
    corrected = demo_workshop.send(
        printed, "confirm", lines=own, corrects=saved["settlement_number"]
    ).json()

    assert corrected["code"] == "demo_print_own_spool"
    assert demo_workshop.net("Own black") == 500
    assert not demo_workshop.is_held_whole("Own black")


def test_a_demo_print_never_says_anything_about_an_own_model(demo_workshop: Workshop) -> None:
    demo_workshop.model("Own hook", is_sample=False)
    plate = demo_workshop.plate("Own hook", "01", "6")
    printed = demo_workshop.observed("Hook", started="18:00", ended="19:00")

    refused = demo_workshop.send(printed, "match", method="PUT", plate_id=str(plate)).json()
    contents = demo_workshop.send(
        printed,
        "contents",
        method="PUT",
        contents=[{"revision_id": str(demo_workshop.revisions["Own hook"]), "copies": 1}],
    ).json()

    assert (refused["code"], contents["code"]) == ("other_kind", "other_kind")
    assert demo_workshop.good_pieces("Own hook") == 0


def test_a_fit_on_a_shared_plate_only_reaches_the_sample_model(demo_workshop: Workshop) -> None:
    """A sample plate can hold a part of the owner's own model."""
    demo_workshop.model("Hook")
    demo_workshop.model("Own hook", is_sample=False)
    plate = demo_workshop.plate("Hook", "01", "6", "Hook", "Own hook")
    printed = demo_workshop.observed("Hook", started="18:00", ended="19:00", plate_id=plate)

    demo_workshop.confirm(
        printed,
        contents=[
            *good(demo_workshop, "Hook", "fit_confirmed"),
            *good(demo_workshop, "Own hook", "fit_confirmed"),
        ],
        lines=[demo_workshop.line("Black A", "6")],
    )

    assert demo_workshop.fit_of("Hook") == "fit_confirmed"
    assert demo_workshop.fit_of("Own hook") == "untested"


def test_an_own_print_never_takes_from_a_sample_spool(demo_workshop: Workshop) -> None:
    add_own_spool(demo_workshop)

    refused = demo_workshop.client.post(
        "/api/v1/printer/attempts",
        json={
            "result": "good",
            "name": "Desk hook",
            "lines": [demo_workshop.line("Black A", "6")],
        },
    ).json()

    assert refused["code"] == "own_print_demo_spool"
    assert demo_workshop.net("Black A") == 183
    assert demo_workshop.client.get("/api/v1/printer/attempts").json()["total"] == 0


# --- Which kind it is -----------------------------------------------------------------------------


def test_criterion_27_the_kind_of_a_logged_print(demo_workshop: Workshop) -> None:
    """Only a sample model while the recorded demo is the source gives a demo print."""
    demo_workshop.model("Headphone hook")
    demo_workshop.model("Own hook", is_sample=False)
    sample = demo_workshop.plate("Headphone hook", "01", None)
    own = demo_workshop.plate("Own hook", "02", None)

    logged = [
        demo_workshop.log(plate_id=str(sample)),
        demo_workshop.log(plate_id=str(own)),
        demo_workshop.log(name="Desk hook"),
        demo_workshop.log(revision_id=str(demo_workshop.revisions["Headphone hook"]), copies=2),
    ]

    assert [one["is_demo"] for one in logged] == [True, False, False, True]


def test_with_an_own_printer_a_sample_model_gives_an_own_print(workshop: Workshop) -> None:
    workshop.model("Headphone hook", is_sample=True)
    plate = workshop.plate("Headphone hook", "01", None)

    logged = workshop.log(
        plate_id=str(plate),
        started_at="19:00",
        ended_at="19:30",
        contents=good(workshop, "Headphone hook"),
        lines=[workshop.line("Black A", "6")],
    )

    assert (logged["is_demo"], workshop.net("Black A")) == (False, 177)
    assert workshop.good_pieces("Headphone hook") == 1


def test_a_print_keeps_its_kind_when_the_source_changes(
    demo_workshop: Workshop, monkeypatch: pytest.MonkeyPatch
) -> None:
    demo_workshop.model("Headphone hook")
    plate = demo_workshop.plate("Headphone hook", "01", None)
    logged = demo_workshop.log(plate_id=str(plate))

    monkeypatch.delenv("FILAMENTRY_REPLAY_URL")
    monkeypatch.setenv("FILAMENTRY_CC2_ENABLED", "true")
    get_settings.cache_clear()

    assert demo_workshop.get(logged["id"])["is_demo"]


def test_a_demo_print_is_on_the_clock_of_the_recording_and_an_own_one_is_not(
    demo_workshop: Workshop,
) -> None:
    demo_workshop.model("Headphone hook")
    plate = demo_workshop.plate("Headphone hook", "01", None)
    demo_id = demo_workshop.log(plate_id=str(plate))["id"]
    own_id = demo_workshop.log(name="Desk hook")["id"]

    with demo_workshop.factory() as session:
        demo, own = (session.get_one(Attempt, UUID(one)) for one in (demo_id, own_id))

        # Both keep the real moment and that of the recording, which places them in the plan.
        assert demo.ended_by == demo.logged_on_recording_at == at("18:16")
        assert own.logged_on_recording_at == at("18:16")
        assert own.ended_by is not None and own.ended_by > at("23:59")
        assert demo.created_at > at("23:59")


def test_weighing_question_exposes_both_clocks(demo_workshop: Workshop) -> None:
    printed = demo_workshop.observed("Hook", started="18:00", ended="19:00")
    real, effective = at("20:00"), at("18:40")
    with demo_workshop.factory.begin() as session:
        spools.record_reading(
            session,
            OWNER,
            demo_workshop.spools["Black A"],
            NewReading(gross_g=Decimal(380), measured_at=real, place_at=effective),
        )

    form = demo_workshop.form(printed)
    [line] = form["lines"]
    question = line["question"]
    assert datetime.fromisoformat(question["weighed_at"]) == real
    assert datetime.fromisoformat(question["effective_weighed_at"]) == effective
    assert question["seen_running"]

    preview = demo_workshop.client.post(
        f"/api/v1/printer/attempts/{printed}/confirm/preview",
        json={
            "version": demo_workshop.get(printed)["version"],
            "basis": form["basis"],
            "result": "good",
            "lines": [demo_workshop.line("Black A", "6")],
        },
    )
    assert preview.status_code == 409, preview.text
    refused = preview.json()
    assert refused["code"] == "weigh_in_during_print"
    assert datetime.fromisoformat(refused["context"]["effective_weighed_at"]) == effective


def test_an_own_print_on_the_demo_printer_gets_no_demo_alert(demo_workshop: Workshop) -> None:
    logged = demo_workshop.log(name="Desk hook", printer_id=str(demo_workshop.printer_id))
    assert logged["is_demo"] is False

    with demo_workshop.factory.begin() as session:
        attempt = session.get_one(Attempt, UUID(logged["id"]))
        alerting.attempt_ended(session, attempt, at("19:00"))
        session.flush()
        wanted = InboxFilter(attempt_id=attempt.id)
        [alert] = inbox.list_incidents(session, wanted, limit=2, offset=0)[0]

        assert not alert.simulated

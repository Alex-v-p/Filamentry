"""What the library shows of the accepted plan, and what it then refuses (D1)."""

from dataclasses import replace
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.catalogue import rows, tile_facts
from filamentry.catalogue.address import CatalogueView
from filamentry.catalogue.model_page import model_page
from filamentry.catalogue.schemas_model import PageAction, ReasonCode
from filamentry.planner import service as planner
from filamentry.planner.removing import remove_plan
from tests.planner_scene import (
    PlannerScene,
    accepted_plan,
    label_prints,
    open_project,
    saturday_evening,
    times_of,
)
from tests.test_planner_builds_support import enclosure_with_parts

pytestmark = pytest.mark.postgres

URL = "/api/v1/catalogue"


def test_the_tile_has_the_next_plate_of_the_plan(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = accepted_plan(session, monkeypatch)
    [facts] = tile_facts.facts(session, [scene.model_id])
    planned = facts.plan.value

    assert planned is not None
    assert times_of(planned.next_start_at) == "Thu 18:15"
    assert (planned.has_started, planned.is_demo, len(planned.plates)) == (False, True, 11)
    assert (planned.plates[0].plate_id, planned.plates[0].reserved_g) == (
        scene.plates["01"],
        Decimal(27),
    )
    assert planned.spools_in_use == ()


def test_a_print_outside_the_plan_is_named_with_the_spools_it_uses(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D1, criterion 36. Its end is unknown, so there is no time, which is never "now"."""
    scene = label_prints(session, monkeypatch)
    planned = planner.plan_facts(session, [scene.model_id])[scene.model_id]
    [label] = planned.spools_in_use

    assert planned.next_start_at is None
    assert (label.print.name, label.is_confirmed) == ("Two-tone label", False)
    assert [one.label for one in label.spools] == ["Black A", "White"]


def test_its_own_reservation_counts_as_free_for_the_model(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D1, criterion 10: everything but the nut holder fits, also while the label prints."""
    scene = label_prints(session, monkeypatch)
    # The enclosure of the scene has plates and no file, and then nothing is judged.
    needs = replace(planner.model_needs(session, [scene.model_id])[scene.model_id], has_file=True)
    check = planner.SpoolCheck(session, keeps_reservations=True)
    [mine] = check.verdicts([needs], loaded_only=False)
    [another] = planner.check_needs(session, [needs], loaded_only=False)

    assert mine.plates_fitting == 11
    # Another copy of it has nothing reserved.
    assert another.plates_fitting != 11


def test_the_row_of_the_gram_filter_has_the_reserved_grams(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    accepted_plan(session, monkeypatch)
    view = CatalogueView(materials=("PETG",), colours=("Black",), max_grams=Decimal(50))
    [row] = rows.grams(session, view).matches

    assert row.planned is not None
    assert (times_of(row.planned.starts_at), row.planned.reserved_g) == ("Thu 18:15", Decimal(27))


# --- Refusing -------------------------------------------------------------------------------------


def refusals(client: TestClient, scene: PlannerScene) -> tuple[int, str | None]:
    scene.session.commit()
    answer = client.post(
        f"{URL}/archive", json={"model_ids": [str(scene.model_id)], "archived": True}
    )

    return answer.status_code, answer.json().get("code")


def test_a_planned_model_is_not_archived_or_deleted(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D1, criterion 13. An open project that isn't planned never stands in the way of archiving."""
    scene = accepted_plan(session, monkeypatch)
    page = model_page(session, scene.model_id)
    [card] = page.revisions

    assert page.can[PageAction.ARCHIVE] is ReasonCode.PLANNED
    assert card.delete_refusal == ReasonCode.PLANNED
    assert scene.plan_id is not None
    session.commit()
    refused = client.get(f"{URL}/models/{scene.model_id}/deletion").json()["refusal"]
    assert refused is not None

    remove_plan(session, OWNER, scene.plan_id)
    session.commit()
    session.expire_all()

    assert model_page(session, scene.model_id).can[PageAction.ARCHIVE] is None


def test_archiving_goes_on_without_a_plan(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    status, _ = refusals(client, open_project(session, monkeypatch))

    assert status == 200


def test_archiving_a_planned_model_names_the_reason(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = accepted_plan(session, monkeypatch)
    session.commit()
    answer = client.post(
        f"{URL}/archive", json={"model_ids": [str(scene.model_id)], "archived": True}
    )

    assert "planned" in answer.text
    session.expire_all()
    assert not model_page(session, scene.model_id).model.is_archived


# --- Pieces ---------------------------------------------------------------------------------------


def test_a_model_with_one_part_has_no_pieces_to_show(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = saturday_evening(session, monkeypatch)

    assert planner.piece_facts(session, [scene.model_id]) == {}


def test_a_build_under_way_counts_its_good_pieces(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = enclosure_with_parts(session, monkeypatch)
    project_id = scene.build()
    before = planner.piece_facts(session, [scene.model_id])[scene.model_id]
    scene.seven_plates_good(project_id)
    after = planner.piece_facts(session, [scene.model_id])[scene.model_id]

    assert (before.pieces_ready, before.pieces_needed, before.is_finished) == (0, 14, False)
    assert (after.pieces_ready, after.times_built) == (6, 0)

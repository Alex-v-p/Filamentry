"""Filament thrown away or added, on a spool of your own and on a sample spool (D4, D9)."""

from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.core.clock import utc_now
from filamentry.filament import service as filament
from filamentry.filament.schemas_weighing import WeighRequest
from filamentry.spools import service as spools
from filamentry.spools.administration import EntryKind
from filamentry.spools.history_contracts import HistoryKind
from filamentry.spools.schemas import AdjustmentRequest
from tests.filament_scene import Scene, at, enclosure_scene, follow
from tests.test_activity_sentences_support import the_entry

pytestmark = pytest.mark.postgres


@pytest.fixture
def demo(session: Session, monkeypatch: pytest.MonkeyPatch) -> Scene:
    """The recording stands still at 18:16, so everything happens at that moment."""
    follow(monkeypatch, is_demo=True)

    return enclosure_scene(session, is_demo=True)


def throw_away(scene: Scene, grams: int, kind: EntryKind = EntryKind.DISPOSAL) -> None:
    request = AdjustmentRequest(kind=kind, grams=Decimal(grams))
    filament.adjust_spool(scene.session, OWNER, scene.spools["Black A"], request)


def weigh(scene: Scene, gross_g: int) -> None:
    request = WeighRequest(gross_g=Decimal(gross_g), heavier_is_right=True)
    filament.save_weighing(scene.session, OWNER, scene.spools["Black A"], request, str(uuid4()))


def left(scene: Scene) -> Decimal | None:
    """What is on Black A. Its history and its explanation end at the same amount."""
    spool_id = scene.spools["Black A"]
    [newest], _ = spools.spool_history(scene.session, spool_id, limit=1, offset=0)
    explained = spools.explain_balance(scene.session, spool_id)
    net_g = scene.free("Black A").net_g

    assert newest.left_g == net_g

    if explained.counted:
        assert explained.counted[-1].balance_g == net_g

    return net_g


def test_a_weighing_after_it_already_contains_what_was_thrown_away(demo: Scene) -> None:
    throw_away(demo, 5)
    assert left(demo) == 187

    weigh(demo, 387)
    assert left(demo) == 187


def test_at_the_same_moment_the_change_saved_last_counts(demo: Scene) -> None:
    weigh(demo, 387)
    throw_away(demo, 5)
    assert left(demo) == 182

    throw_away(demo, 20, EntryKind.RECEIPT)
    assert left(demo) == 202

    weigh(demo, 400)
    assert left(demo) == 200


@pytest.mark.parametrize("weighed_since", [False, True])
def test_an_undo_stands_where_the_change_stood(demo: Scene, weighed_since: bool) -> None:
    weigh(demo, 387)
    throw_away(demo, 5)

    if weighed_since:
        weigh(demo, 382)

    undone = spools.undo(demo.session, OWNER, the_entry(demo.session, "ledger.adjusted").id)
    # The weighing since then saw the spool without the 5 g, so the undo changes nothing.
    assert left(demo) == (182 if weighed_since else 187)

    assert undone.event_id is not None
    spools.undo(demo.session, OWNER, undone.event_id)
    assert left(demo) == 182


def test_the_history_shows_the_real_time(demo: Scene) -> None:
    throw_away(demo, 5)
    lines, _ = spools.spool_history(demo.session, demo.spools["Black A"], limit=10, offset=0)
    [line] = [line for line in lines if line.kind is HistoryKind.THREW_AWAY]
    entry = the_entry(demo.session, "ledger.adjusted")

    assert line.happened_at is not None
    assert (utc_now() - line.happened_at).total_seconds() < 60
    # The moment of the recording would stand there as "On 23 December, 18:16."
    assert "18:16" not in entry.summary


def test_your_own_spool_goes_by_the_real_clock(
    client: TestClient, session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    follow(monkeypatch)

    with session_factory.begin() as session:
        spool_id = enclosure_scene(session).spools["Black A"]

    url = f"/api/v1/spools/{spool_id}/adjustments"
    change = {"kind": "disposal", "grams": "5"}
    earlier = {**change, "occurred_at": at("07:00").isoformat()}
    key = {"Idempotency-Key": str(uuid4())}
    first = client.post(url, json=change, headers=key)

    assert (first.status_code, first.json()["net_g"]) == (201, "187")
    assert client.post(url, json=change, headers=key).json() == first.json()
    # From before the weighing of 08:00, which contains it.
    assert client.post(url, json=earlier).json()["net_g"] == "187"

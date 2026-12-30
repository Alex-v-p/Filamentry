"""Owner answers, slot corrections and balances across the hold-rule upgrade.

All prints run from 10:00 to 11:00 without reservations. Case 7 is also exercised by
the original order-of-corrections test. A print answer, Move and Undo each take one tap.
"""

from decimal import Decimal
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.core.quick_contracts import ResultPatch
from filamentry.core.quick_contracts import UsageLine as Edit
from filamentry.core.signals import Provenance
from filamentry.filament import service as filament
from filamentry.imports import service as imports
from filamentry.imports.contracts import ChannelRequirement, NewPlate, PlateContent
from filamentry.library import service as library
from filamentry.library.contracts import NewModel, NewRevision
from filamentry.printer import completion
from filamentry.printer.contracts import OwnerResult
from filamentry.printer.models import Attempt
from filamentry.spools import service as spools
from filamentry.spools.administration import NewReading
from filamentry.spools.contracts import SlotChange, SlotKind
from filamentry.spools.models import LedgerEntry, SettlementLine, SettlementRow
from tests.filament_scene import Scene, at, empty_scene, follow
from tests.test_filament_late_swap_routes import ATTEMPTS, Desk
from tests.test_filament_slots_later import (
    booked,
    clip,
    confirm,
    correct,
    fill_slot,
    move_grams,
    new_scene,
    request,
    undo,
)
from tests.test_filament_unknown_since import weigh

pytestmark = pytest.mark.postgres


@pytest.fixture
def scene(session: Session, monkeypatch: pytest.MonkeyPatch) -> Scene:
    follow(monkeypatch)
    return new_scene(session)


def unnumbered(scene: Scene, plate: UUID | None = None) -> Attempt:
    return scene.end(
        scene.start_print("Clip", started="10:00", seen="10:15", plate_id=plate), "11:00"
    )


def test_undo_preserves_an_open_line_the_owner_added_before_the_swap(scene: Scene) -> None:
    """1. C's unknown amount is an answer in its own right."""
    scene.load(1, "Black A")
    printed = unnumbered(scene)
    scene.confirm(printed, {"Black A": "9", "Black C": None})
    before = spools.attempt_usage(scene.session, printed.id)
    assert scene.free("Black C").new_plates_g == 0
    changed = filament.change_slot(scene.session, OWNER, request(scene, "10:30", spool="Black C"))
    assert changed.event_id
    undo(scene, changed.event_id)
    assert booked(scene, printed) == {"Black A": 9, "Black C": None}
    assert scene.amounts("Black A", "Black C") == [(183, 183), (176, 0)]
    assert {line.line_id for line in spools.attempt_usage(scene.session, printed.id).lines} == {
        line.line_id for line in before.lines
    }


def two_colours(scene: Scene) -> UUID:
    scene.add("White", 150)
    model = library.create_model(scene.session, OWNER, NewModel("Clip"))
    revision = library.add_revision(scene.session, OWNER, NewRevision(model.part_id, "a"))
    return imports.create_plate(
        scene.session,
        OWNER,
        NewPlate(
            model_id=model.model_id,
            name="Two colours",
            contents=(PlateContent(revision, 1),),
            channels=(
                ChannelRequirement(1, "PETG", "Black", None, Decimal(5)),
                ChannelRequirement(2, "PETG", "White", None, Decimal(7)),
            ),
            duration_s=3600,
            provenance=Provenance.MANUAL,
        ),
    )


def answer(scene: Scene, client: TestClient, printed: Attempt, *lines: dict[str, str]) -> None:
    scene.session.commit()
    response = client.post(
        f"{ATTEMPTS}/{printed.id}/confirm",
        json={"version": printed.version, "result": "good", "lines": lines},
    )
    assert response.status_code == 200, response.text
    scene.session.expire_all()


def test_one_answer_in_two_inferred_slots_still_leaves_white_open(
    scene: Scene, client: TestClient
) -> None:
    """2. Moving A to slot 2 doesn't answer the other original colour."""
    plate = two_colours(scene)
    scene.add("Black B", 158)
    scene.load(1, "Black A")
    scene.load(2, "Black B")
    printed = unnumbered(scene, plate)
    scene.load(1, "Black C", "10:15")
    scene.load(2, "Black A", "10:30")
    answer(scene, client, printed, {"spool_id": str(scene.spools["Black A"]), "grams": "9"})
    assert scene.free("Black A").net_g == 183
    assert scene.amounts("White") == [(150, 0)]
    assert booked(scene, printed)[None] is None


@pytest.fixture
def desk(
    client: TestClient, session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> Desk:
    follow(monkeypatch)
    with session_factory.begin() as session:
        bench = empty_scene(session)
        for name in ("A", "B", "C"):
            bench.add(name, 100)
    owner = Desk(client, session_factory, bench.spools)
    owner.put_in(None, "A", "08:05")
    owner.put_in(2, "B", "08:05")
    return owner


def test_a_channel_number_cannot_move_a_split_to_an_earlier_weighing(desk: Desk) -> None:
    """3. Undo the 98 g weighing. The earlier 100 g reading may precede all 6 g."""
    desk.weigh("B", 100, "10:10")
    b = desk.spools["B"]
    with desk.factory.begin() as session:
        saved = spools.record_reading(
            session, OWNER, b, NewReading(gross_g=Decimal(298), measured_at=at("10:15"))
        )
    printed = desk.log(desk.line("A", "1"), desk.line("B", "6", after_weigh_in_g="4"))
    assert saved.event_id
    desk.undo(str(saved.event_id))
    debits = (
        select(LedgerEntry.grams, LedgerEntry.began_at, LedgerEntry.occurred_at)
        .join(SettlementLine, SettlementLine.id == LedgerEntry.settlement_line_id)
        .where(
            SettlementLine.attempt_id == UUID(printed),
            SettlementLine.grams == 6,
            SettlementLine.superseded_by_id.is_(None),
        )
        .order_by(LedgerEntry.occurred_at)
    )
    with desk.factory() as session:
        assert spools.free_filament(session, [b])[b].new_plates_g == 94
        before = session.execute(debits).all()
        assert [tuple(row) for row in before] == [
            (Decimal(-2), at("10:00"), at("10:15")),
            (Decimal(-4), at("10:15"), at("11:00")),
        ]
    change = desk.put_in(None, "B", "09:00")
    assert desk.move(change)["moved"] == [printed]
    with desk.factory() as session:
        assert spools.free_filament(session, [b])[b].new_plates_g == 93
        assert session.execute(debits).all() == before
        original = session.scalars(
            select(SettlementLine).where(
                SettlementLine.attempt_id == UUID(printed),
                SettlementLine.grams == 6,
                SettlementLine.superseded_by_id.is_(None),
            )
        ).one()
        assert original.channel == 2 and original.split_at == at("10:15")
        assert original.after_weigh_in_g == 4


def test_a_third_correction_moves_only_the_feeders_six_grams(desk: Desk) -> None:
    """4. The holder's 9 g stay on B when C replaces A in feeder 2."""
    printed = desk.log(desk.line("A", "9"), desk.line("B", "6"))
    steps: list[tuple[int | None, str, str]] = [
        (None, "B", "09:00"),
        (2, "A", "09:00"),
        (2, "C", "09:30"),
    ]
    for channel, spool, since in steps:
        change = desk.put_in(channel, spool, since)
        if spool == "C":
            assert [Decimal(row["grams"]) for row in change["confirmed_prints"]] == [Decimal(6)]
        assert desk.move(change)["moved"] == [printed]
    assert desk.lines(printed) == {("B", None, Decimal(9)), ("C", 2, Decimal(6))}
    assert desk.left() == {"A": Decimal(100), "B": Decimal(91), "C": Decimal(94)}


def test_editing_grams_keeps_the_holder_separate_from_feeder_two(desk: Desk) -> None:
    printed = desk.log(desk.line("A", "9"), desk.line("B", "6"))
    assert desk.move(desk.put_in(None, "B", "09:00"))["moved"] == [printed]
    url = f"{ATTEMPTS}/{printed}"
    before = desk.client.get(url).json()
    edited = desk.client.post(
        f"{url}/confirm",
        json={
            "version": before["version"],
            "corrects": before["settlement_number"],
            "result": "good",
            "lines": [desk.line("B", "8"), desk.line("B", "6", channel=2)],
        },
    )
    assert edited.status_code == 200, edited.text
    change = desk.put_in(None, "C", "09:30")
    assert [Decimal(row["grams"]) for row in change["confirmed_prints"]] == [Decimal(8)]
    assert desk.move(change)["moved"] == [printed]
    assert desk.lines(printed) == {("C", None, Decimal(8)), ("B", 2, Decimal(6))}
    assert desk.left() == {"A": Decimal(100), "B": Decimal(94), "C": Decimal(92)}


def test_an_unknown_next_arrival_keeps_the_legacy_balance_and_debit(scene: Scene) -> None:
    """5. Only D's arrival is uncertain. C's recorded debit still follows the scale."""
    scene.add("Black D", 100)
    scene.load(1, "Black A", "09:00")
    printed = clip(scene)
    weigh(scene, "Black C", 176, "10:15")
    scene.load(1, "Black C", "10:30")
    confirm(scene, printed, ("Black A", "0"), ("Black C", "9"))
    scene.load(1, "Black C", "10:05")
    c = scene.spools["Black C"]
    entries = select(LedgerEntry.id, LedgerEntry.grams).where(LedgerEntry.spool_id == c)
    before = scene.session.execute(entries).all()
    assert [row.grams for row in before] == [Decimal(-9)]
    assert scene.amounts("Black C") == [(167, 167)]
    spools.assign_slot(
        scene.session,
        OWNER,
        SlotChange(
            scene.slots_id,
            SlotKind.FEEDER,
            1,
            scene.spools["Black D"],
            since_unknown=True,
            now=at("12:00"),
        ),
    )
    scene.session.expire_all()
    assert scene.session.execute(entries).all() == before
    assert scene.amounts("Black C") == [(167, 167)]
    assert not scene.free("Black C").is_upper_bound
    [last], _ = spools.spool_ledger(scene.session, c, limit=1, offset=0)
    assert last.balance_g == 167


@pytest.mark.parametrize("withdraw", [False, True])
def test_correcting_an_omitted_swap_to_noon_releases_c(scene: Scene, *, withdraw: bool) -> None:
    """6. The owner answered only A. C came from the inferred slot."""
    scene.load(1, "Black A")
    printed = unnumbered(scene)
    scene.load(1, "Black C", "10:30")
    scene.confirm(printed, {"Black A": "9"})
    assert booked(scene, printed) == {"Black A": 9, "Black C": None}
    assert scene.free("Black C").new_plates_g == 0
    if withdraw:
        filament.change_slot(scene.session, OWNER, request(scene, None, spool="Black C"))
        assert scene.free("Black C").new_plates_g == 0
    filament.change_slot(scene.session, OWNER, request(scene, "12:00", spool="Black C"))
    assert booked(scene, printed) == {"Black A": 9}
    assert scene.amounts("Black A", "Black C") == [(183, 183), (176, 176)]


def test_a_whole_print_move_answers_the_provisional_question(scene: Scene) -> None:
    """7. C was there for the whole print once A's arrival is corrected to noon."""
    fill_slot(scene)
    printed = clip(scene)
    confirm(scene, printed, ("Black A", "9"))
    correct(scene, None)
    assert scene.free("Black C").new_plates_g == 0
    changed = correct(scene, "12:00")
    move_grams(scene, changed)
    assert booked(scene, printed) == {"Black C": 9}
    assert printed.settlement_complete
    assert scene.amounts("Black A", "Black C") == [(192, 192), (167, 167)]


def test_one_tap_suggestions_do_not_claim_an_uncertain_swap_when_editing_a(scene: Scene) -> None:
    scene.load(1, "Black A", "09:00")
    printed = clip(scene)
    filament.change_slot(scene.session, OWNER, request(scene, None, spool="Black C"))
    good = completion.QuickConfirmation(result=OwnerResult.GOOD, request=ResultPatch())
    completion.confirm(scene.session, OWNER, printed, good, "one-tap")
    assert booked(scene, printed) == {"Black A": None, "Black C": None}
    edit = Edit(spool_id=scene.spools["Black A"], channel=1, grams="8")
    change = completion.QuickConfirmation(request=ResultPatch(patch=True, lines=[edit]))
    completion.confirm(scene.session, OWNER, printed, change, "edit-only-a")
    assert booked(scene, printed) == {"Black A": 8, "Black C": None}
    assert scene.free("Black C").new_plates_g == 0
    filament.change_slot(scene.session, OWNER, request(scene, "12:00", spool="Black C"))
    assert booked(scene, printed) == {"Black A": 8}
    assert scene.amounts("Black A", "Black C") == [(184, 184), (176, 176)]


def test_zero_answers_one_unnumbered_colour_only(scene: Scene, client: TestClient) -> None:
    """8. A single explicit zero cannot release the other colour."""
    printed = unnumbered(scene, two_colours(scene))
    answer(scene, client, printed, {"grams": "0"})
    lines = spools.attempt_usage(scene.session, printed.id).lines
    assert len(lines) == 2 and {line.grams for line in lines} == {None, Decimal(0)}
    [shown] = scene.session.scalars(
        select(SettlementRow.forms_shown).where(SettlementRow.attempt_id == printed.id)
    ).one()
    assert [place["is_answered"] for place in shown] == [True, False]
    assert scene.amounts("White") == [(150, 0)]


def test_separate_unnumbered_amounts_keep_both_answers(scene: Scene, client: TestClient) -> None:
    """9. The original black and white questions have independent identities."""
    printed = unnumbered(scene, two_colours(scene))
    answer(scene, client, printed, {"grams": "5"}, {"grams": "7"})
    usage = spools.attempt_usage(scene.session, printed.id)
    assert len(usage.lines) == 2 and len({line.line_id for line in usage.lines}) == 2
    assert all(line.line_id is not None for line in usage.lines)
    assert all(line.spool_id is None and line.channel is None for line in usage.lines)
    assert {line.grams for line in usage.lines} == {Decimal(5), Decimal(7)}
    assert usage.total_g == 12 and not usage.total_is_minimum
    assert scene.amounts("White") == [(150, 0)]
    assert not scene.session.scalar(select(LedgerEntry.id))

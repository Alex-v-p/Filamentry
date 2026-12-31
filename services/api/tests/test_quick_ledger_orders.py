"""Known-time balances after each prefix of a three-action day, including repeated actions."""

from dataclasses import dataclass, replace
from decimal import Decimal
from itertools import product
from uuid import UUID, uuid4

import pytest
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.printer import print_acts, requests, undoing
from filamentry.printer.models import Attempt
from filamentry.printer.schemas import ConfirmRequest, LogAttemptRequest
from filamentry.spools import service as spools
from filamentry.spools.administration import NewReading
from tests.filament_scene import at, empty_scene, follow

pytestmark = pytest.mark.postgres

ACTIONS = ("log", "confirm", "weigh", "slot", "undo", "correct")


@dataclass(frozen=True)
class Day:
    # Three one-gram logs to undo and a ten-gram print to correct, all on A before 10.
    left: tuple[int, int] = (87, 100)
    loaded: int = 0
    corrected: int = 10
    undone: int = 0
    weighed_a: bool = False

    def change(self, index: int, delta: int) -> Day:
        a, b = self.left
        return replace(self, left=(a + delta, b) if index == 0 else (a, b + delta))


def test_balances_in_every_three_step_order(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The oracle uses only addition and replacement at a weighing, independently of the ledger.

    Undo and Correct target distinct earlier prints, so either can come first. The times of
    later actions keep increasing. A past correction cannot change a newer scale reading.
    """
    scene = empty_scene(session)
    follow(monkeypatch)
    spools_used = (scene.add("Black A", 100), scene.add("Black B", 100))
    scene.load(1, "Black A")

    def log(hour: int, minute: int, spool: UUID, amount: int) -> print_acts.Done:
        request = LogAttemptRequest.model_validate(
            {
                "name": f"Hand log {hour}-{minute}",
                "result": "good",
                "outside_plan": True,
                "started_at": at(f"{hour}:{minute}"),
                "ended_at": at(f"{hour}:{minute + 5}"),
                "lines": [{"spool_id": spool, "grams": str(amount)}],
            }
        )
        return print_acts.log(
            session, OWNER, requests.new_attempt_of(session, request), str(uuid4())
        )

    def answer(record: Attempt, **changes: object) -> None:
        request = ConfirmRequest.model_validate(
            {"patch": True, "version": record.version, **changes}
        )
        form = requests.confirmation_of(session, record, request)
        print_acts.save_result(session, OWNER, record.id, record.version, form, str(uuid4()))

    earlier = [log(9, minute, spools_used[0], 1) for minute in (0, 10, 20)]
    target = log(9, 30, spools_used[0], 10).attempt
    [line] = spools.attempt_usage(session, target.id).lines

    def apply(state: Day, action: str, hour: int) -> Day:
        index = state.loaded
        spool = spools_used[index]
        if action == "slot":
            scene.load(1, ("Black A", "Black B")[1 - index], f"{hour}:00")
            return replace(state, loaded=1 - index)
        if action == "weigh":
            # 200 g tare. Only this spool gets a new anchor.
            net = 70 - hour
            spools.record_reading(
                session,
                OWNER,
                spool,
                NewReading(gross_g=Decimal(net + 200), measured_at=at(f"{hour}:00")),
            )
            changed = state.change(index, net - state.left[index])
            return replace(changed, weighed_a=state.weighed_a or index == 0)
        if action == "undo":
            previous = earlier[state.undone]
            assert previous.undo_id is not None
            assert undoing.undo(session, OWNER, previous.undo_id) == [previous.attempt.id]
            restored = state.change(0, 0 if state.weighed_a else 1)
            return replace(restored, undone=state.undone + 1)
        if action == "correct":
            new = state.corrected - 2
            answer(
                target,
                corrects=target.settlement_number,
                lines=[{"line_id": line.line_id, "grams": str(new)}],
            )
            changed = state.change(0, 0 if state.weighed_a else 2)
            return replace(changed, corrected=new)
        if action == "log":
            log(hour, 0, spool, 5)
            return state.change(index, -5)

        assert action == "confirm"
        report = scene.start_print(f"Reported {hour}", 1, started=f"{hour}:00", seen=f"{hour}:04")
        scene.end(report, f"{hour}:05")
        answer(report, result="good", lines=[{"spool_id": spool, "channel": 1, "grams": "7"}])
        return state.change(index, -7)

    seen: set[tuple[str, ...]] = set()

    def walk(state: Day, steps: tuple[str, ...]) -> None:
        session.flush()
        stocks = spools.free_filament(session, spools_used)
        for spool, net in zip(spools_used, state.left, strict=True):
            free = stocks[spool]
            assert (free.net_g, free.reserved_g, free.free_g, free.new_plates_g) == (
                Decimal(net),
                Decimal(0),
                Decimal(net),
                Decimal(net),
            ), steps
        seen.add(steps)
        if len(steps) < 3:
            for action in ACTIONS:
                # The next branch starts with precisely the history of the common prefix.
                point = session.begin_nested()
                try:
                    walk(apply(state, action, 10 + len(steps)), (*steps, action))
                finally:
                    point.rollback()

    walk(Day(), ())
    assert seen == {steps for n in range(4) for steps in product(ACTIONS, repeat=n)}

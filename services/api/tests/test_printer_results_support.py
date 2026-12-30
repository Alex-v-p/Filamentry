"""A workshop with the numbers of D6: real spools, plates, models and prints. Holds no tests.

Black A has 183 g, with 27 g reserved for plate 01 and 147 g for the rear sleeve. Everything the
owner does goes through the API; what the printer did is written down as the observer does it.
"""

from collections.abc import Iterator
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER, ActivityFilter
from filamentry.core.settings import get_settings
from filamentry.library import service as library
from filamentry.library.contracts import NewModel, NewPart, NewRevision
from filamentry.library.records import recorded_as_demo
from filamentry.printer import service as printer
from filamentry.printer.contracts import AttemptState
from filamentry.printer.models import Attempt, Printer
from filamentry.printer.own_slots import slots_id
from filamentry.spools import service as spools
from filamentry.spools.administration import NewReading
from filamentry.spools.contracts import SlotChange, SlotKind
from filamentry.spools.free_filament_types import FreeFilament
from tests.filament_scene import Scene, at, empty_scene, follow

ATTEMPTS = "/api/v1/printer/attempts"
UNDO = "/api/v1/printer/undo"


def key() -> dict[str, str]:
    return {"Idempotency-Key": str(uuid4())}


@dataclass
class Workshop:
    client: TestClient
    factory: sessionmaker[Session]
    printer_id: UUID
    spools: dict[str, UUID]
    runs: dict[str, UUID]
    is_demo: bool = False
    revisions: dict[str, UUID] = field(default_factory=dict)
    models: dict[str, UUID] = field(default_factory=dict)

    @property
    def slots_id(self) -> UUID:
        """Under which the slots stand: an own printer has the owner's own ones."""
        return slots_id(self.printer_id, simulated=self.is_demo)

    # --- What there is ---

    def model(self, name: str, *parts: str, is_sample: bool | None = None) -> UUID:
        """A model with these parts, or a simple one. Its revisions go by the name of the part."""
        with self.factory.begin() as session:
            if self.is_demo if is_sample is None else is_sample:
                with recorded_as_demo(at("08:00")):
                    return self._model(session, name, parts)

            return self._model(session, name, parts)

    def _model(self, session: Session, name: str, parts: tuple[str, ...]) -> UUID:
        created = library.create_model(session, OWNER, NewModel(name))
        part_ids = [created.part_id]

        if parts:
            library.rename_part(session, OWNER, created.part_id, parts[0])

        for other in parts[1:]:
            part_ids.append(library.add_part(session, OWNER, NewPart(created.model_id, other)))

        for part, part_id in zip(parts or (name,), part_ids, strict=True):
            self.revisions[part] = library.add_revision(session, OWNER, NewRevision(part_id, "a"))

        self.models[name] = created.model_id

        return created.model_id

    def plate(
        self,
        model: str,
        name: str,
        grams: str | None,
        *parts: str,
        copies: int = 1,
        colour: str = "Black",
        **more: Any,
    ) -> UUID:
        """A plate in PETG of one colour, with the owner's own estimate, which is a current one."""
        response = self.client.post(
            "/api/v1/imports/plates",
            json={
                "model_id": str(self.models[model]),
                "name": name,
                "slicer_plate_id": name,
                **more,
                "contents": [
                    {"revision_id": str(self.revisions[part]), "copies": copies}
                    for part in parts or (model,)
                ],
                "channels": []
                if grams is None
                else [{"channel": 1, "material": "PETG", "colour_name": colour, "grams": grams}],
            },
            headers=key(),
        )
        assert response.status_code == 201, response.text

        return UUID(response.json()["plate_id"])

    def two_colour_plate(self, model: str, name: str) -> UUID:
        """Black and white PETG, 2.1 g and 5.9 g."""
        response = self.client.post(
            "/api/v1/imports/plates",
            json={
                "model_id": str(self.models[model]),
                "name": name,
                "slicer_plate_id": name,
                "contents": [{"revision_id": str(self.revisions[model]), "copies": 1}],
                "channels": [
                    {"channel": 1, "material": "PETG", "colour_name": "Black", "grams": "2.1"},
                    {"channel": 2, "material": "PETG", "colour_name": "White", "grams": "5.9"},
                ],
            },
            headers=key(),
        )
        assert response.status_code == 201, response.text

        return UUID(response.json()["plate_id"])

    def leave_out_waste(self, attempt_id: UUID) -> None:
        """As if its estimate came from a plain .gcode that somebody confirmed, which the app can't
        do yet (``ASSUMPTION(confirm-estimate)``)."""
        with self.factory.begin() as session:
            attempt = session.get_one(Attempt, attempt_id)
            attempt.start_estimates = [
                {**one, "provenance": "slicer", "waste_missing": True}
                for one in attempt.start_estimates or []
            ]

    # --- What the printer did ---

    def observed(
        self,
        label: str,
        *slots: int,
        started: str,
        ended: str | None = None,
        state: AttemptState = AttemptState.SUCCEEDED,
        seen: str | None = None,
        plate_id: UUID | None = None,
        run: str | None = None,
        possibly_the_same: bool = False,
    ) -> UUID:
        with self.factory.begin() as session:
            scene = self._scene(session)
            attempt = scene.start_print(
                label, *(slots or (1,)), started=started, seen=seen or ended or started
            )
            attempt.possible_duplicate = possibly_the_same
            attempt_id = attempt.id

            if ended is not None:
                scene.end(attempt, ended, state)

        if plate_id is not None:
            self.link(attempt_id, plate_id, run)

        return attempt_id

    def end(
        self, attempt_id: UUID, ended: str, state: AttemptState = AttemptState.SUCCEEDED
    ) -> None:
        with self.factory.begin() as session:
            self._scene(session).end(session.get_one(Attempt, attempt_id), ended, state)

    def _scene(self, session: Session) -> Scene:
        return Scene(
            session, session.get_one(Printer, self.printer_id), dict(self.spools), dict(self.runs)
        )

    def reached(self, clock: str) -> None:
        """How far the recording got."""
        with self.factory.begin() as session:
            session.get_one(Printer, self.printer_id).last_observed_at = at(clock)

    # --- What the owner does ---

    def get(self, attempt_id: UUID | str) -> dict[str, Any]:
        response = self.client.get(f"{ATTEMPTS}/{attempt_id}")
        assert response.status_code == 200, response.text
        found: dict[str, Any] = response.json()

        return found

    def send(
        self,
        attempt_id: UUID | str,
        action: str,
        *,
        method: str = "POST",
        headers: dict[str, str] | None = None,
        **body: Any,
    ) -> Any:
        """The refusal too. The version is the present one unless the body has it."""
        if "version" not in body and action != "folded":
            body["version"] = self.get(attempt_id)["version"]

        return self._twice(method, f"{ATTEMPTS}/{attempt_id}/{action}", body, headers or key())

    def _twice(self, method: str, url: str, body: dict[str, Any], headers: dict[str, str]) -> Any:
        """Sends every request a second time, which never changes anything."""
        first = self.client.request(method, url, json=body, headers=headers)
        after = self.everything()
        again = self.client.request(method, url, json=body, headers=headers)

        # A refusal ends its key; a save gives its first answer again.
        assert again.status_code == (first.status_code if first.is_success else 409)
        assert self.everything() == after

        return first

    def everything(self) -> object:
        """All that a repeat could change: every spool, and every print with its version."""
        with self.factory() as session:
            free = spools.free_filament(session, self.spools.values())
            prints = session.execute(
                select(Attempt.id, Attempt.version, Attempt.settlement_number).order_by(Attempt.id)
            ).all()

        return free, [tuple(one) for one in prints]

    def _saved(self, response: Any) -> dict[str, Any]:
        assert response.status_code in (200, 201), response.text
        saved: dict[str, Any] = response.json()

        return saved

    def link(self, attempt_id: UUID, plate_id: UUID, run: str | None = None) -> dict[str, Any]:
        body: dict[str, Any] = {"plate_id": str(plate_id)}

        if run is not None:
            body["planned_run_id"] = str(self.runs[run])

        return self._saved(self.send(attempt_id, "match", method="PUT", **body))

    def unlink(self, attempt_id: UUID) -> dict[str, Any]:
        return self._saved(self.send(attempt_id, "match/undo"))

    def confirm(self, attempt_id: UUID | str, result: str = "good", **body: Any) -> dict[str, Any]:
        return self._saved(self.send(attempt_id, "confirm", result=result, **body))

    def log(self, result: str | None = "good", **body: Any) -> dict[str, Any]:
        """Times are clock times of the day of the workshop."""
        for name in ("started_at", "ended_at"):
            if name in body:
                body[name] = at(body[name]).isoformat()

        return self._saved(self._twice("POST", ATTEMPTS, {"result": result, **body}, key()))

    def undo(self, undo_id: str) -> Any:
        return self._twice("POST", UNDO, {"undo_id": undo_id}, key())

    def merge(self, attempt_id: UUID | str, other_id: UUID | str, **body: Any) -> dict[str, Any]:
        return self._saved(self.send(attempt_id, "merge", other_attempt_id=str(other_id), **body))

    def waiting(self) -> dict[str, Any]:
        found: dict[str, Any] = self.client.get(f"{ATTEMPTS}/to-confirm").json()

        return found

    def accept(self, *rows: dict[str, Any]) -> dict[str, Any]:
        """The first group as it is now, or these rows of an older list."""
        prints = [
            {
                "attempt_id": row["attempt"]["id"],
                "version": row["attempt"]["version"],
                "basis": row["basis"],
            }
            for row in rows or self.waiting()["with_estimate"]
        ]
        url = f"{ATTEMPTS}/accept-estimates"

        return self._saved(self._twice("POST", url, {"prints": prints}, key()))

    def form(self, attempt_id: UUID | str) -> dict[str, Any]:
        response = self.client.get(f"{ATTEMPTS}/{attempt_id}/form")
        assert response.status_code == 200, response.text
        found: dict[str, Any] = response.json()

        return found

    def line(self, spool: str | None, grams: str | None, **more: Any) -> dict[str, Any]:
        return {
            "spool_id": None if spool is None else str(self.spools[spool]),
            "channel": 1,
            "grams": grams,
            **more,
        }

    def swap(self, slot: int, spool: str | None, since: str) -> None:
        """The owner says what is in a slot since then. None: "I don't know"."""
        with self.factory.begin() as session:
            change = SlotChange(
                self.slots_id,
                SlotKind.FEEDER,
                slot,
                None if spool is None else self.spools[spool],
                at(since),
                move=True,
            )

            if spool is None:
                spools.clear_slot(session, OWNER, change)
            else:
                spools.assign_slot(session, OWNER, change)

    def weigh(self, spool: str, net_g: int, clock: str) -> UUID:
        """The weighing of Filament. Returns its entry in the history."""
        with self.factory.begin() as session:
            place_at = at(clock) if self.is_demo else None
            reading = NewReading(
                gross_g=Decimal(net_g) + 200, measured_at=at(clock), place_at=place_at
            )
            spools.record_reading(session, OWNER, self.spools[spool], reading)

            return self._entry_of_weighing(session, self.spools[spool])

    def weigh_now(self, session: Session, spool: str, net_g: int) -> None:
        reading = NewReading(gross_g=Decimal(net_g) + 200)
        spools.record_reading(session, OWNER, self.spools[spool], reading)

    def _entry_of_weighing(self, session: Session, spool_id: UUID) -> UUID:
        wanted = ActivityFilter(item_ids=(spool_id,), actions=("spool.weighed",))
        [entry], _ = activity.list_events(session, wanted, limit=1)

        return entry.id

    def undo_weighing(self, event_id: UUID) -> None:
        with self.factory.begin() as session:
            spools.undo(session, OWNER, event_id)

    def read_usage_again(self, *attempt_ids: UUID) -> None:
        """What Filament does after a weighing, a slot change or an undo there."""
        with self.factory.begin() as session:
            printer.read_open_usage(session, attempt_ids)

    # --- What is left ---

    def free(self, spool: str) -> FreeFilament:
        with self.factory() as session:
            spool_id = self.spools[spool]

            return spools.free_filament(session, [spool_id])[spool_id]

    def net(self, spool: str) -> object:
        return self.free(spool).net_g

    def new_plates(self, *names: str) -> list[object]:
        """What a new plate can get of each."""
        return [self.free(name).new_plates_g for name in names]

    def is_held_whole(self, spool: str) -> bool:
        """New plates get nothing of it, because nobody knows what a print takes or took."""
        return any(hold.grams is None and hold.counts for hold in self.free(spool).holds)

    def reserved(self, spool: str) -> object:
        return self.free(spool).listed_g

    def good_pieces(self, model: str) -> int:
        found = self.client.get(f"/api/v1/library/models/{self.models[model]}").json()

        return sum(
            revision["copies"]["confirmed_good"]
            for part in found["parts"]
            for revision in part["revisions"]
        )

    def fit_of(self, model: str) -> str:
        found = self.client.get(f"/api/v1/library/models/{self.models[model]}").json()
        fit: str = found["parts"][0]["revisions"][0]["fit"]

        return fit

    def to_confirm(self) -> dict[str, str | None]:
        """Per print that waits, why it needs a number; None: it can be accepted."""
        found = self.client.get(f"{ATTEMPTS}/to-confirm")
        assert found.status_code == 200, found.text
        groups = found.json()

        return {
            row["attempt"]["id"]: row["reason"]
            for row in (*groups["with_estimate"], *groups["needs_number"])
        }


def make_workshop(
    client: TestClient,
    factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    *,
    is_demo: bool = False,
) -> Workshop:
    with factory.begin() as session:
        scene = empty_scene(session, is_demo=is_demo)
        scene.add("Black A", 183)
        scene.add("Black C", 176)
        scene.add("White", 584)
        scene.reserve("Black A", "Plate 01", "27", "21.54")
        scene.reserve("Black A", "Rear sleeve", "147", "133.14")
        scene.reserve("Black C", "Lower panel", "162", "147")
        scene.load(1, "Black A")
        scene.load(2, "White")
        scene.load(3, None)
        made = Workshop(
            client, factory, scene.printer.id, scene.spools, scene.runs, is_demo=is_demo
        )

    follow(monkeypatch, is_demo=is_demo)

    return made


@pytest.fixture
def workshop(
    client: TestClient, session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> Iterator[Workshop]:
    """The owner's own printer and spools."""
    yield make_workshop(client, session_factory, monkeypatch)
    get_settings.cache_clear()


@pytest.fixture
def demo_workshop(
    client: TestClient, session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> Iterator[Workshop]:
    """The recorded demo with the sample spools."""
    yield make_workshop(client, session_factory, monkeypatch, is_demo=True)
    get_settings.cache_clear()

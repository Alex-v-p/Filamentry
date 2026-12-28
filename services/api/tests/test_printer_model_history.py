"""The prints of one model: rows, filters, counts, totals and cost (D2, "Print history")."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.signals import Provenance
from filamentry.imports import service as imports
from filamentry.imports.contracts import ChannelRequirement, EstimateState, NewPlate, PlateContent
from filamentry.library import service as library
from filamentry.library.contracts import ImportedPrint, NewPart, NewRevision, PrintOutcome
from filamentry.library.models import Part
from filamentry.printer import completion, print_edits
from filamentry.printer.completion import Confirmation
from filamentry.printer.contracts import AttemptOrigin, AttemptState, OwnerResult
from filamentry.printer.models import Attempt, AttemptContentRow
from filamentry.spools.contracts import UsageLine
from tests.filament_scene import Scene, empty_scene, follow
from tests.test_library_page_support import Sleeve

pytestmark = pytest.mark.postgres

ENDED = datetime(2026, 1, 12, 18, tzinfo=UTC)


class Prints:
    def __init__(self, client: TestClient, scene: Scene, sleeve: Sleeve) -> None:
        self.client, self.scene, self.sleeve = client, scene, sleeve

    def add(
        self,
        label: str | None,
        result: OwnerResult | None,
        used: dict[str, str | None] | None = None,
        *,
        year: int = 2026,
    ) -> Attempt:
        """A print that ended, and what the owner said about it."""
        session = self.scene.session
        ended = ENDED.replace(year=year)
        attempt = Attempt(
            origin=AttemptOrigin.MANUAL,
            state=AttemptState.SUCCEEDED,
            label="sleeve",
            started_at=ended.replace(hour=17),
            ended_after=ended,
            ended_by=ended,
            usage_lines=[],
        )
        session.add(attempt)
        session.flush()

        if label is not None:
            session.add(
                AttemptContentRow(
                    attempt_id=attempt.id, revision_id=self.sleeve.revisions[label], copies=1
                )
            )

        session.flush()
        self.scene.tell(attempt)

        if used:
            self.scene.confirm(attempt, used)

        attempt.owner_result = result

        return attempt

    def get(self, **filters: Any) -> dict[str, Any]:
        self.scene.session.commit()
        response = self.client.get(
            f"/api/v1/printer/models/{self.sleeve.id}/prints", params=filters
        )
        assert response.status_code == 200, response.text
        found: dict[str, Any] = response.json()

        return found


@pytest.fixture
def prints(session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch) -> Prints:
    follow(monkeypatch)
    scene = empty_scene(session)
    scene.add("Black A", 500, price="21.99")
    scene.add("White", 500)

    return Prints(client, scene, Sleeve(session, "a", "b"))


def test_counts_and_totals_name_what_is_unknown(prints: Prints) -> None:
    """C9: a print costs its share of the spool, and an unknown cost is never 0."""
    prints.add("b", OwnerResult.GOOD, {"Black A": "12.7"})
    prints.add("a", OwnerResult.PARTLY_GOOD, {"White": "10"})
    prints.add("a", OwnerResult.FAILED, {"Black A": None})
    prints.add("a", OwnerResult.CANCELLED, {"Black A": "0"})
    prints.add("b", None)
    found = prints.get()

    assert found["counts"] == {"prints": 4, "good": 2, "failed": 1, "cancelled": 1}
    assert (found["grams"]["known_g"], found["grams"]["prints_unknown"]) == ("22.7", 1)
    assert (found["cost"]["known"], found["cost"]["prints_unknown"]) == ("0.28", 2)
    assert [one["cost"] for one in found["items"] if one["revision_labels"] == ["b"]] == ["0.28"]
    # Not confirmed: on top, and in none of the counts.
    assert [one["is_confirmed"] for one in found["open"]] == [False]


def test_the_filters_combine(prints: Prints) -> None:
    prints.add("b", OwnerResult.GOOD, {"Black A": "12.7"})
    prints.add("a", OwnerResult.GOOD, {"White": "10"}, year=2025)
    prints.add("a", OwnerResult.FAILED, {"Black A": "3"})
    prints.add("b", None)
    a = str(prints.sleeve.revisions["a"])

    assert prints.get(revision_id=a)["counts"]["prints"] == 2
    assert prints.get(revision_id=a, result="failed")["counts"]["prints"] == 1
    assert prints.get(colour_name="white")["grams"]["known_g"] == "10"
    assert prints.get(year=2025)["total"] == 1
    assert prints.get(is_revision_unknown=True)["total"] == 0
    # An open print is under All only.
    assert prints.get(result="good")["open"] == []

    choices = prints.get(result="failed")["choices"]
    assert (choices["years"], len(choices["filaments"])) == ([2026, 2025], 2)
    assert len(prints.get(limit=1)["items"]) == 1


def test_history_from_before_the_app_is_there_without_a_page(prints: Prints) -> None:
    library.record_imported_print(
        prints.scene.session,
        ImportedPrint(
            prints.sleeve.revisions["a"],
            PrintOutcome.FAILED,
            material="PETG",
            colour_name="Black",
            grams=None,
        ),
    )
    prints.add("b", OwnerResult.GOOD, {"Black A": "12.7"})
    found = prints.get()

    assert [one["print"] is None for one in found["items"]] == [False, True]
    old = found["items"][1]
    assert (old["result"], old["used_g"], old["cost"], old["ended_at"]) == (
        "failed",
        None,
        None,
        None,
    )
    assert found["counts"]["prints"] == 2


def test_imported_history_counts_as_it_was_reported(prints: Prints) -> None:
    """Nobody can confirm it: the owner never gives it a result."""
    for state, result in ((AttemptState.SUCCEEDED, "good"), (AttemptState.FAILED, "failed")):
        imported = prints.add("a", None)
        imported.origin = AttemptOrigin.IMPORTED
        imported.state = state
        imported.history_grams = Decimal("23.1")
        assert prints.get(result=result)["total"] == 1

    found = prints.get()
    assert (found["open"], found["grams"]["known_g"]) == ([], "46.2")
    assert found["counts"] == {"prints": 2, "good": 1, "failed": 1, "cancelled": 0}


def test_the_prints_of_a_removed_part_stay_in_the_history(prints: Prints) -> None:
    session = prints.scene.session
    clip = library.add_part(
        session, OWNER, NewPart(prints.sleeve.id, "Clip", first_part_name="Sleeve")
    )
    prints.sleeve.revisions["clip"] = library.add_revision(session, OWNER, NewRevision(clip, "1"))
    prints.add("clip", OwnerResult.GOOD, {"Black A": "5"})
    before = prints.get()
    session.get_one(Part, clip).archived_at = ENDED

    assert before["total"] == 1
    assert prints.get() == before


def test_a_good_print_gives_the_plate_its_figures(prints: Prints) -> None:
    """E6 of D3."""
    session = prints.scene.session
    plate_id = imports.create_plate(
        session,
        OWNER,
        NewPlate(prints.sleeve.id, "Plate 1", (PlateContent(prints.sleeve.revisions["b"], 1),)),
    )

    attempts: dict[str | None, Attempt] = {}

    def confirm(
        result: OwnerResult, grams: str | None, seconds: int = 3600
    ) -> list[Decimal | None]:
        attempt = attempts[grams] = prints.add("b", None)
        attempt.plate_id = plate_id
        attempt.elapsed_s = seconds
        used_g = None if grams is None else Decimal(grams)
        used = (UsageLine(prints.scene.spools["Black A"], None, used_g, Provenance.MANUAL),)
        completion.confirm(
            session, OWNER, attempt, Confirmation(result=result, lines=used), str(uuid4())
        )

        return last_prints()

    def last_prints() -> list[Decimal | None]:
        return [
            one.total_grams
            for one in imports.figure_sets(session, [plate_id])[plate_id]
            if one.summary.origin == "last_print"
        ]

    assert confirm(OwnerResult.FAILED, "9") == []
    assert confirm(OwnerResult.GOOD, None) == []
    assert confirm(OwnerResult.GOOD, "5", seconds=2) == []
    assert confirm(OwnerResult.GOOD, "12.7") == [Decimal("12.7")]
    assert confirm(OwnerResult.GOOD, "6", seconds=59) == [Decimal("12.7")]

    # Two sleeves were on it, for the same grams and time.
    [as_logged] = imports.figure_sets(session, [plate_id])[plate_id]
    corrected = attempts["12.7"]
    revision_id = prints.sleeve.revisions["b"]
    print_edits.edit_contents(
        session, OWNER, corrected.id, corrected.version, {revision_id: 2}, is_everything=True
    )
    [as_corrected] = imports.figure_sets(session, [plate_id])[plate_id]
    assert last_prints() == [Decimal("12.7")]
    assert as_corrected.summary.estimate_id != as_logged.summary.estimate_id
    assert as_corrected.summary.state is EstimateState.OLD

    # It wasn't good after all.
    failed = Confirmation(result=OwnerResult.FAILED)
    completion.confirm(session, OWNER, attempts["12.7"], failed, str(uuid4()))
    assert last_prints() == []


def test_prints_of_other_models_are_not_there(prints: Prints) -> None:
    other = Sleeve(prints.scene.session, "a", name="Another")
    prints.add("a", OwnerResult.GOOD, {"Black A": "5"})
    prints.scene.session.commit()

    def total(model_id: UUID) -> int:
        found = prints.client.get(f"/api/v1/printer/models/{model_id}/prints").json()

        return int(found["total"])

    assert (total(other.id), total(prints.sleeve.id)) == (0, 1)
    assert prints.client.get(f"/api/v1/printer/models/{uuid4()}/prints").status_code == 404


def test_an_unlinked_print_that_matches_is_offered(prints: Prints) -> None:
    """M36.6: two of the four facts, here the name and the file."""
    prints.sleeve.attach("b", "sleeve.3mf")
    imports.create_plate(
        prints.scene.session,
        OWNER,
        NewPlate(
            model_id=prints.sleeve.id,
            name="Plate 1",
            contents=(PlateContent(prints.sleeve.revisions["b"], 1),),
            channels=(ChannelRequirement(1, "PETG", "Black", None, Decimal("12.7")),),
        ),
    )
    unlinked = prints.add(None, None)
    prints.scene.session.commit()
    found = prints.client.get(f"/api/v1/printer/models/{prints.sleeve.id}/possible-prints").json()

    assert [one["print"]["print"]["attempt_id"] for one in found["items"]] == [str(unlinked.id)]

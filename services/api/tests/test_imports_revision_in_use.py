"""The library announces which revision is in use, and the plates hold that one (D3, E9 and E10)."""

from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core import listeners
from filamentry.imports import service as imports
from filamentry.imports.contracts import (
    ChannelRequirement,
    EstimateState,
    NewPlate,
    PlateContent,
    PlateRequirement,
)
from filamentry.library import service as library
from filamentry.library.contracts import (
    FitNote,
    FitResult,
    NewModel,
    NewPart,
    NewRevision,
    PrintFact,
    PrintOutcome,
)
from filamentry.library.in_use import RevisionInUse
from filamentry.library.models import Revision

BLACK = ChannelRequirement(1, "PETG", "Black", None, Decimal("12.5"))


@dataclass
class Scene:
    """One part with revision 1 on a plate with typed figures."""

    session: Session
    model_id: UUID
    part_id: UUID
    first: UUID
    plate_id: UUID

    @property
    def plate(self) -> PlateRequirement:
        self.session.flush()

        return imports.plate_requirements(self.session, [self.plate_id])[self.plate_id]

    @property
    def revision(self) -> UUID:
        [content] = self.plate.contents

        return content.revision_id

    @property
    def state(self) -> EstimateState | None:
        return self.plate.state.state if self.plate.state else None

    def revise(self, label: str = "2") -> UUID:
        return library.add_revision(self.session, OWNER, NewRevision(self.part_id, label))


@pytest.fixture
def scene(session: Session) -> Scene:
    created = library.create_model(session, OWNER, NewModel("Hook"))
    first = library.add_revision(session, OWNER, NewRevision(created.part_id, "1"))
    plate_id = imports.create_plate(
        session,
        OWNER,
        NewPlate(
            created.model_id,
            "Plate 1",
            (PlateContent(first, 2, channels=(1,)),),
            channels=(BLACK,),
            duration_s=3600,
        ),
    )

    return Scene(session, created.model_id, created.part_id, first, plate_id)


def archive(scene: Scene, revision_id: UUID) -> None:
    row = scene.session.get_one(Revision, revision_id)
    library.update_revision(
        scene.session,
        OWNER,
        revision_id,
        version=row.version,
        label=row.label,
        notes=None,
        archived=True,
    )


def fits(scene: Scene, revision_id: UUID) -> None:
    library.record_fit(
        scene.session,
        OWNER,
        FitNote(revision_id, FitResult.FIT_CONFIRMED, None, date(2026, 1, 5)),
    )


def failed_print(scene: Scene, revision_id: UUID) -> None:
    attempt_id = uuid4()
    fact = PrintFact(
        attempt_id,
        revision_id,
        PrintOutcome.FAILED,
        copies=1,
        copies_good=0,
        copies_failed=1,
        finished_at=datetime(2026, 1, 5, tzinfo=UTC),
    )
    library.record_prints(scene.session, attempt_id, [fact])


@pytest.mark.postgres
def test_an_added_revision_makes_the_figures_old_and_going_back_makes_them_current(
    scene: Scene,
) -> None:
    assert scene.state is EstimateState.CURRENT

    second = scene.revise()
    assert (scene.revision, scene.state) == (second, EstimateState.OLD)
    assert scene.plate.holds_older_version
    # The copies and the filaments of the part stay.
    assert scene.plate.contents == (PlateContent(second, 2, channels=(1,)),)

    library.set_preferred(scene.session, OWNER, scene.first, True)
    assert (scene.revision, scene.state) == (scene.first, EstimateState.CURRENT)


@pytest.mark.postgres
def test_a_deleted_revision_brings_back_the_one_before(scene: Scene) -> None:
    second = scene.revise()
    archive(scene, second)

    assert (scene.revision, scene.state) == (scene.first, EstimateState.CURRENT)


@pytest.mark.postgres
def test_a_failed_print_brings_no_other_revision_into_use(scene: Scene) -> None:
    """D2, "Revision in use" (I52): only the owner switches it."""
    second = scene.revise()
    failed_print(scene, second)

    assert (scene.revision, scene.state) == (second, EstimateState.OLD)


@pytest.mark.postgres
def test_a_fit_brings_no_other_revision_into_use(scene: Scene) -> None:
    second = scene.revise()
    fits(scene, scene.first)
    assert (scene.revision, scene.state) == (second, EstimateState.OLD)

    library.set_preferred(scene.session, OWNER, scene.first, True)
    assert (scene.revision, scene.state) == (scene.first, EstimateState.CURRENT)

    # A revision that is only added changes nothing while the owner chose another one (E8).
    scene.revise("3")
    assert (scene.revision, scene.state) == (scene.first, EstimateState.CURRENT)


@pytest.mark.postgres
def test_merging_and_splitting_parts_leave_the_revision_in_use(scene: Scene) -> None:
    session = scene.session
    library.rename_part(session, OWNER, scene.part_id, "Hook")
    other = library.add_part(session, OWNER, NewPart(scene.model_id, "Hook again"))
    later = library.add_revision(session, OWNER, NewRevision(other, "2"))
    assert scene.revision == scene.first

    library.merge_parts(session, OWNER, other, scene.part_id)
    assert (scene.revision, scene.state) == (scene.first, EstimateState.CURRENT)

    library.split_part(session, OWNER, scene.part_id, [later], "Apart")
    assert (scene.revision, scene.state) == (scene.first, EstimateState.CURRENT)


@pytest.mark.postgres
def test_a_choice_that_was_undone_shows_at_the_next_read(scene: Scene) -> None:
    """The library doesn't announce an undo, so the read compares by itself."""
    session = scene.session
    second = scene.revise()
    library.set_preferred(session, OWNER, scene.first, True)
    assert scene.revision == scene.first

    session.get_one(Revision, scene.first).preferred_at = None
    session.flush()

    assert (scene.revision, scene.state) == (second, EstimateState.OLD)


@pytest.mark.postgres
def test_what_a_listener_does_is_in_the_same_transaction(
    scene: Scene, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(_session: Session, _event: RevisionInUse) -> None:
        raise RuntimeError("no")

    monkeypatch.setitem(listeners._listeners, RevisionInUse, [fail])

    with pytest.raises(RuntimeError), scene.session.begin_nested():
        scene.revise()

    assert [one.label for one in scene.session.query(Revision)] == ["1"]


def test_a_listener_hears_an_announcement_once(monkeypatch: pytest.MonkeyPatch) -> None:
    heard: list[str] = []

    def listen(_session: Session, event: str) -> None:
        heard.append(event)

    monkeypatch.setitem(listeners._listeners, str, [])
    listeners.subscribe(str, listen)
    listeners.subscribe(str, listen)
    listeners.announce(Session(), "news")

    assert heard == ["news"]

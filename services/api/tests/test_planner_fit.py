"""Fit checks: what the owner says about test prints, and what that lets go."""

import pytest
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.library import service as library
from filamentry.library.contracts import FitResult
from filamentry.library.contracts_page import FitReason
from filamentry.planner import draft, fit_checks
from filamentry.planner.plan_contracts import DraftKind, FitCheckAnswer
from filamentry.planner.schemas_builds import FitAnswers, FitPartAnswer, FitPlateAnswer, FitSaved
from filamentry.planner.schemas_draft import FitCheckChange
from filamentry.printer import service as printer
from tests.test_planner_builds_support import PartsScene, enclosure_with_parts

pytestmark = pytest.mark.postgres

TESTS = {"01": ("Clip test", "Sleeve test"), "02": ("Four-bay gauge",)}


@pytest.fixture
def scene(session: Session, monkeypatch: pytest.MonkeyPatch) -> PartsScene:
    return enclosure_with_parts(session, monkeypatch)


def answer(
    scene: PartsScene,
    project_id: object,
    number: str,
    *said: FitCheckAnswer,
    reason: FitReason | None = None,
    parts: tuple[str, ...] | None = None,
) -> FitPlateAnswer:
    names = parts or TESTS[number]
    given = said * len(names) if len(said) == 1 else said

    return FitPlateAnswer(
        run_id=scene.run(project_id, number),  # type: ignore[arg-type]
        parts=[
            FitPartAnswer(part_id=scene.parts[name], answer=one)
            for name, one in zip(names, given, strict=True)
        ],
        reason=reason,
    )


def save(scene: PartsScene, *plates: FitPlateAnswer) -> FitSaved:
    return fit_checks.save_answers(scene.session, OWNER, FitAnswers(plates=list(plates)))


def test_when_all_fit_the_others_go_on(scene: PartsScene) -> None:
    project_id = scene.build()
    scene.print_plate("01", project_id)
    scene.print_plate("02", project_id, started="2026-01-15 14:00")

    first = save(scene, answer(scene, project_id, "01", FitCheckAnswer.FITS))
    assert (first.all_fit, first.is_open) == (False, True)
    # The page shows both, because the same plates wait for them. Two open projects have a plate 01.
    page = fit_checks.open_checks(scene.session, None)
    assert [plate.plate.number for plate in page.plates] == ["P01", "P02"]
    assert len(page.waiting) == 9

    last = save(scene, answer(scene, project_id, "02", FitCheckAnswer.FITS))
    assert (last.all_fit, last.is_open, last.needs_new_plan) == (True, False, False)
    assert fit_checks.open_checks(scene.session, None).plates == []

    # It goes to the library, per part.
    refs = library.revision_refs(scene.session, list(scene.revisions.values()))
    assert refs[scene.revisions["Clip test"]].fit is FitResult.FIT_CONFIRMED


@pytest.mark.parametrize("reason", [None, FitReason.TOO_TIGHT])
def test_a_misfit_asks_for_a_new_plan_and_confirms_no_print(
    scene: PartsScene, reason: FitReason | None
) -> None:
    """Quick plan §2 allows a failed fit verdict alone, including on an unconfirmed print."""
    project_id = scene.build()
    attempt = scene.print_plate("01", project_id, is_confirmed=False)

    if reason is None:
        verdict = answer(scene, project_id, "01", FitCheckAnswer.DOES_NOT_FIT)
    else:
        verdict = answer(
            scene,
            project_id,
            "01",
            FitCheckAnswer.DOES_NOT_FIT,
            FitCheckAnswer.FITS,
            reason=reason,
        )

    saved = save(scene, verdict)
    assert (saved.all_fit, saved.needs_new_plan) == (False, True)
    page = fit_checks.open_checks(scene.session, scene.plates["01"])
    [plate] = [one for one in page.plates if one.plate.run_id == verdict.run_id]
    assert plate.reason == reason
    assert {part.part_id: part.answer for part in plate.parts} == {
        part.part_id: part.answer for part in verdict.parts
    }
    assert len(page.waiting) == 9
    [summary] = printer.attempts_for_runs(scene.session, [scene.run(project_id, "01")])
    assert summary.attempt_id == attempt.id
    assert not summary.usage_confirmed
    assert scene.part(project_id, "Clip test").to_confirm == 1
    refs = library.revision_refs(scene.session, list(scene.revisions.values()))
    assert refs[scene.revisions["Clip test"]].fit is FitResult.POOR_FIT


def test_a_misfit_reason_without_a_failed_part_is_refused(scene: PartsScene) -> None:
    project_id = scene.build()
    scene.print_plate("01", project_id, is_confirmed=False)
    before = fit_checks.open_checks(scene.session, scene.plates["01"])
    verdict = answer(scene, project_id, "01", FitCheckAnswer.FITS, reason=FitReason.TOO_TIGHT)
    with pytest.raises(InvalidInputError, match="A reason only goes with a part"):
        save(scene, verdict)

    assert fit_checks.open_checks(scene.session, scene.plates["01"]) == before


def test_not_sure_is_no_answer(scene: PartsScene) -> None:
    project_id = scene.build()
    scene.print_plate("01", project_id)

    saved = save(scene, answer(scene, project_id, "01", FitCheckAnswer.NOT_SURE))

    assert (saved.all_fit, saved.is_open, saved.needs_new_plan) == (False, True, False)
    refs = library.revision_refs(scene.session, list(scene.revisions.values()))
    assert refs[scene.revisions["Clip test"]].fit is FitResult.UNTESTED


def test_a_print_that_runs_cant_be_answered(scene: PartsScene) -> None:
    project_id = scene.build()

    with pytest.raises(ConflictError) as refused:
        save(scene, answer(scene, project_id, "01", FitCheckAnswer.FITS))

    assert refused.value.code == "not_ended"


@pytest.mark.parametrize(("good", "lets_go"), [(0, False), (1, True)])
def test_one_good_rail_that_fits_lets_the_others_go(
    scene: PartsScene, good: int, lets_go: bool
) -> None:
    """D5, criterion 52: a failed plate keeps them waiting, a partly good one that fits doesn't."""
    session = scene.session
    project_id = scene.build()
    rails = [scene.plates[one] for one in ("07", "08", "09")]
    check = FitCheckChange(
        kind=DraftKind.FIT_CHECK,
        project_id=project_id,
        plate_id=scene.plates["03"],
        waiting_plate_ids=rails,
    )
    draft.change_draft(session, [check])
    draft.store_in_projects(session, draft.used_changes(session))
    scene.print_plate("03", project_id, good={"Drive rail": good})

    if good:
        save(scene, answer(scene, project_id, "03", FitCheckAnswer.FITS, parts=("Drive rail",)))

    checks = fit_checks.ProjectChecks(session, scene.project(project_id))
    assert (scene.plates["03"] not in checks.open_plates()) == lets_go
    assert scene.part(project_id, "Drive rail").still_to_do == 8 - good

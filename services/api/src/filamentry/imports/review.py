"""What adding a file would do: it is added for real, and taken back at once."""

import hashlib
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER, Actor
from filamentry.core.errors import DomainError
from filamentry.core.plan_port import plan
from filamentry.core.plan_schemas import FiguresEffectOut
from filamentry.imports import applying, settling
from filamentry.imports.applied import Applied, Subject
from filamentry.imports.contracts_adding import WaitingFor
from filamentry.imports.schemas_adding import ImportDraft, PlateOutcomeOut, ReviewOut
from filamentry.imports.settling import ModelBefore


@dataclass(frozen=True)
class Filed:
    applied: Applied
    review: ReviewOut
    tick_basis: str


class _TakenBack(Exception):
    """Ends the savepoint of a review."""


def file_subject(
    session: Session, actor: Actor, subject: Subject, tick_basis: str | None = None
) -> Filed:
    """Files it as the draft says. The caller takes everything back when it can't be saved."""
    belongs = subject.draft.belongs_to
    before = settling.model_before(session, belongs.model_id if belongs else None)
    applied = applying.apply(session, actor, subject)

    return outcome(session, actor, subject.draft, applied, before, tick_basis=tick_basis)


def outcome(
    session: Session,
    actor: Actor,
    draft: ImportDraft,
    applied: Applied,
    before: ModelBefore,
    *,
    tick_basis: str | None,
) -> Filed:
    """What the filed files do to the plates, once the answers about their figures are in."""
    settled = settling.settle(session, actor, draft, applied, before, tick_basis=tick_basis)

    if not applied.filed and not applied.waiting_for:
        applied.waiting_for.add(WaitingFor.NOTHING_TO_ADD)

    waiting_for = sorted(applied.waiting_for)
    review = ReviewOut(
        questions=applied.questions,
        parts=applied.parts,
        plates=settled.plates,
        revisions=settled.revisions,
        can_save=not waiting_for,
        waiting_for=waiting_for,
        outcome_key="",
        ticks_cleared=settled.ticks_cleared,
        plan=_of_plan(session, settled.plates),
    )

    return Filed(applied, with_key(review), settled.tick_basis)


def _of_plan(session: Session, plates: Sequence[PlateOutcomeOut]) -> list[FiguresEffectOut]:
    """Read before the filing is taken back, so by the figures that the plates would have."""
    changed = [one.plate_id for one in plates if one.is_in_file and one.plate_id is not None]
    effects = plan().effects_of_figures(session, changed)

    return [
        FiguresEffectOut.model_validate(effects[plate_id])
        for plate_id in changed
        if plate_id in effects
    ]


def with_key(review: ReviewOut) -> ReviewOut:
    """A fingerprint of everything the page shows. IDs of what is new aren't in it."""
    shown = json.dumps(
        review.model_dump(mode="json", exclude={"outcome_key", "plan"}), sort_keys=True
    )

    return review.model_copy(
        update={"outcome_key": hashlib.sha256(shown.encode()).hexdigest()[:32]}
    )


def look_ahead(
    session: Session, subject: Subject, tick_basis: str | None = None
) -> tuple[ReviewOut, str]:
    """The review of an import, and the basis of its ticks."""
    return taken_back(session, lambda: file_subject(session, OWNER, subject, tick_basis))


def taken_back(session: Session, file: Callable[[], Filed]) -> tuple[ReviewOut, str]:
    """Runs the filing and takes it back, so nothing of it is stored.

    What can't be done, such as adding to a model that was archived meanwhile, is a part of the
    answer: the page still opens.
    """
    filed: Filed | None = None

    try:
        with session.begin_nested():
            filed = file()
            raise _TakenBack
    except _TakenBack:
        pass
    except DomainError as problem:
        return _refused(problem), ""

    if filed is None:
        raise RuntimeError("The review ended without an outcome.")

    return filed.review, filed.tick_basis


def _refused(problem: DomainError) -> ReviewOut:
    return with_key(
        ReviewOut(
            questions=[],
            parts=[],
            plates=[],
            revisions=[],
            can_save=False,
            waiting_for=[WaitingFor.ANSWER],
            outcome_key="",
            problem_code=problem.code,
        )
    )


def revision_ids_since(session: Session, model_id: UUID, before: frozenset[UUID]) -> list[UUID]:
    now = settling.model_before(session, model_id).revision_ids

    return sorted(now - before)

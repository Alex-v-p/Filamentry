"""After a late, older file the current revision stays in use: a verdict switches nothing."""

from collections.abc import Callable
from dataclasses import dataclass
from uuid import UUID, uuid4

import pytest
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.library import service as library
from filamentry.library.contracts import FitNote, FitResult, NewRevision
from filamentry.library.revisions import local_today
from tests.test_imports_certain_links import next_version, revisions_in_use
from tests.test_imports_support import Importer, fake_reader, importer, library_notes
from tests.test_imports_unsure_answers import (
    BASE,
    CHANGED_BASE,
    LEFT,
    Kit,
    give,
    known_kit,
    new_revision_of,
)

__all__ = ["fake_reader", "importer", "library_notes"]

pytestmark = pytest.mark.postgres


@dataclass
class Base:
    """The part Base: v2 is from the newest file, v3 from an older one that was answered later."""

    kit: Kit
    importer: Importer
    session_factory: sessionmaker[Session]

    def revision(self, label: str) -> UUID:
        with self.session_factory() as session:
            context = library.model_context(session, self.kit.model_id)

            return next(
                revision.ref.revision_id
                for part in context.parts
                if part.part_id == self.kit.parts["base"]
                for revision in part.revisions
                if revision.ref.revision_label == label
            )

    def in_use(self) -> str:
        with self.session_factory() as session:
            return revisions_in_use(session, self.kit.model_id)["base"]

    def owner(self, act: Callable[[Session], object]) -> None:
        with self.session_factory() as session, session.begin():
            act(session)

    def judge(self, label: str, verdict: FitResult, attempt_id: UUID | None) -> None:
        note = FitNote(self.revision(label), verdict, None, local_today(), attempt_id)
        self.owner(lambda session: library.record_fit(session, OWNER, note))

    def choose(self, label: str) -> None:
        revision_id = self.revision(label)
        self.owner(lambda session: library.set_preferred(session, OWNER, revision_id, True))

    def import_next_version(self) -> None:
        objects = LEFT | {"base": ("base", "base-10")}
        record = next_version(self.importer, self.kit, objects, "kit-4")
        give(self.importer, self.session_factory, self.kit, record, new_revision_of("base"))


@pytest.fixture
def base(importer: Importer, session_factory: sessionmaker[Session]) -> Base:
    kit = known_kit(importer, session_factory, LEFT | BASE)
    older = next_version(importer, kit, LEFT | CHANGED_BASE)
    newer = next_version(importer, kit, LEFT | {"base": ("base", "base-9")}, "kit-3")
    give(importer, session_factory, kit, newer, new_revision_of("base"))
    give(importer, session_factory, kit, older, new_revision_of("base"))
    part = Base(kit, importer, session_factory)
    assert part.in_use() == "v2"

    return part


@pytest.mark.parametrize("attempt_id", [None, uuid4()], ids=["by-hand", "with-a-print"])
@pytest.mark.parametrize(
    ("label", "verdict"),
    [
        ("v3", FitResult.FIT_CONFIRMED),
        ("v2", FitResult.POOR_FIT),
        ("v2", FitResult.FAILED),
    ],
)
def test_the_owners_verdict_switches_nothing(
    base: Base, label: str, verdict: FitResult, attempt_id: UUID | None
) -> None:
    """D2, criterion 52: only the owner brings another revision into use."""
    base.judge(label, verdict, attempt_id)

    assert base.in_use() == "v2"


def test_a_revision_added_by_hand_comes_into_use(base: Base) -> None:
    new = NewRevision(base.kit.parts["base"], "by hand")
    base.owner(lambda session: library.add_revision(session, OWNER, new))

    assert base.in_use() == "by hand"


@pytest.mark.parametrize("label", ["v2", "v3"])
def test_the_owners_choice_survives_the_next_import(base: Base, label: str) -> None:
    base.choose(label)
    base.import_next_version()

    assert base.in_use() == label


def test_the_next_version_comes_into_use_without_a_choice(base: Base) -> None:
    base.import_next_version()

    assert base.in_use() == "v4"

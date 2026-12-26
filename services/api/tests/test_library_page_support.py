"""A simple model with files, revisions and prints for the tests of its page. Holds no tests."""

from datetime import UTC, datetime
from decimal import Decimal
from io import BytesIO
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER, ActivityFilter
from filamentry.core.signals import Provenance
from filamentry.library import service as library
from filamentry.library.contracts import (
    FileRole,
    GeometryFacts,
    NewModel,
    NewModelFile,
    NewRevision,
    PrintFact,
    PrintOutcome,
)
from filamentry.library.models import Revision
from filamentry.library.page import model_page
from filamentry.library.schemas_page import LibraryModelPage, RevisionCard

GOOD, FAILED = PrintOutcome.SUCCESS, PrintOutcome.FAILED

PRINTED_AT = datetime(2025, 12, 1, 12, tzinfo=UTC)


class Sleeve:
    """The model "Sleeve", with these revisions, added in this order."""

    def __init__(self, session: Session, *labels: str, name: str = "Sleeve") -> None:
        self.session = session
        created = library.create_model(session, OWNER, NewModel(name))
        self.id = created.model_id
        self.part_id = created.part_id
        self.revisions: dict[str, UUID] = {}

        for label in labels:
            self.add(label)

    def add(self, label: str, *, use_now: bool | None = None) -> UUID:
        new = NewRevision(self.part_id, label, use_now=use_now)
        self.revisions[label] = library.add_revision(self.session, OWNER, new)

        return self.revisions[label]

    @property
    def page(self) -> LibraryModelPage:
        self.session.flush()

        return model_page(self.session, self.id)

    def card(self, label: str) -> RevisionCard:
        return next(one for one in self.page.revisions if one.label == label)

    @property
    def in_use(self) -> str | None:
        return next((one.label for one in self.page.revisions if one.is_in_use), None)

    def version(self, label: str) -> int:
        self.session.flush()

        return self.session.get_one(Revision, self.revisions[label]).version

    def printed(
        self,
        label: str,
        outcome: PrintOutcome = GOOD,
        *,
        at: datetime = PRINTED_AT,
        attempt_id: UUID | None = None,
        material: str | None = "PETG",
        copies: tuple[int, int] | None = None,
    ) -> UUID:
        attempt_id = attempt_id or uuid4()
        good, failed = copies or ((1, 0) if outcome is GOOD else (0, 1))
        fact = PrintFact(
            attempt_id,
            self.revisions[label],
            outcome,
            copies=good + failed,
            copies_good=good,
            copies_failed=failed,
            finished_at=at,
            material=material,
            colour_name="Black" if material else None,
            grams=Decimal("12.7"),
        )
        library.record_prints(self.session, attempt_id, [fact])

        return attempt_id

    def attach(
        self,
        label: str | None,
        name: str,
        size: tuple[int, int, int] | None = None,
        *,
        unit: str | None = None,
        plates: tuple[tuple[int, int, int], ...] = (),
        content: bytes | None = None,
        role: FileRole = FileRole.MODEL,
        watched_path: str | None = None,
    ) -> UUID:
        """The file as it was read: ``unit`` is what the file itself says."""
        stored = library.store_file(self.session, BytesIO(content or uuid4().bytes))
        file_id = library.attach_file(
            self.session,
            OWNER,
            NewModelFile(
                self.id,
                self.revisions[label] if label else None,
                stored.id,
                name,
                role,
                watched_path,
            ),
        )

        if size is not None:
            x, y, z = size
            library.record_geometry(
                self.session,
                stored.id,
                GeometryFacts(
                    Decimal(x),
                    Decimal(y),
                    Decimal(z),
                    unit=unit,
                    unit_provenance=Provenance.SLICER if unit else None,
                    triangle_count=12,
                    component_count=1,
                    plate_sizes=tuple((Decimal(a), Decimal(b), Decimal(c)) for a, b, c in plates),
                ),
            )

        return file_id


def newest_entry(session: Session) -> UUID:
    entries, _ = activity.list_events(session, ActivityFilter(), limit=1)

    return entries[0].id


def entry_count(session: Session) -> int:
    return activity.list_events(session, ActivityFilter(), limit=1)[1]

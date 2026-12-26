"""What filing an import takes and gives, shared by the steps of ``applying.py``."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from uuid import UUID

from filamentry.imports.contracts import FilamentChoice
from filamentry.imports.contracts_adding import WaitingFor
from filamentry.imports.models import ImportRecord, Plate
from filamentry.imports.schemas import PartProposalOut
from filamentry.imports.schemas_adding import ImportDraft, QuestionOut


@dataclass(frozen=True)
class Subject:
    """One import: its own file, the files that go with it, and what the owner said."""

    record: ImportRecord
    draft: ImportDraft
    partners: Sequence[ImportRecord] = ()
    # Its figures are for another filament than the plate has.
    for_filaments: tuple[FilamentChoice, ...] | None = None


@dataclass
class Applied:
    """What filing it did, and what still has to be said."""

    model_id: UUID | None = None
    is_new_model: bool = False
    filed: list[ImportRecord] = field(default_factory=list)
    questions: list[QuestionOut] = field(default_factory=list)
    parts: list[PartProposalOut] = field(default_factory=list)
    waiting_for: set[WaitingFor] = field(default_factory=set)
    # The number in the file to the plate it became.
    plate_of_number: dict[str, Plate] = field(default_factory=dict)

    def add(self, other: Applied) -> None:
        """Another file for the same model."""
        self.filed += other.filed
        self.questions += other.questions
        self.parts += other.parts
        self.waiting_for |= other.waiting_for
        self.plate_of_number |= other.plate_of_number

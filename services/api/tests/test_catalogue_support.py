"""A library for the catalogue tests. Holds no tests itself.

Everything in it is real: models, parts, revisions, files, plates and prints, made through the
public functions of the library and the imports.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from io import BytesIO
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.signals import Provenance
from filamentry.imports import service as imports
from filamentry.imports.contracts import ChannelRequirement, NewPlate, PlateContent
from filamentry.library import service as library
from filamentry.library.contracts import (
    Filament,
    FileRole,
    ImportedPrint,
    NewModel,
    NewModelFile,
    NewPart,
    NewRevision,
    PartKind,
    PrintOutcome,
)

# Each model is opened a minute before the one that was added before it.
OPENED_AT = datetime(2026, 1, 10, tzinfo=UTC)

PRINTED_AT = datetime(2026, 1, 1, tzinfo=UTC)

type Colours = Mapping[tuple[str | None, str | None], str | None]

BLACK = ("PETG", "Black")
WHITE = ("PETG", "White")


@dataclass
class MadeModel:
    model_id: UUID
    name: str
    filaments: list[Filament]
    revisions: dict[str | None, UUID]


@dataclass
class MadeLibrary:
    """Its models, the last opened one first."""

    session: Session
    models: list[MadeModel] = field(default_factory=list)

    def add(
        self,
        name: str,
        *filaments: tuple[str | None, str | None],
        parts: Mapping[str, PartKind] | None = None,
        quantity: int = 1,
        has_file: bool = True,
    ) -> MadeModel:
        created = library.create_model(self.session, OWNER, NewModel(name))
        part_ids: dict[str | None, UUID] = {None: created.part_id}

        if quantity > 1:
            library.update_part(self.session, OWNER, created.part_id, quantity=quantity)

        if parts:
            part_ids = {
                part: library.add_part(
                    self.session, OWNER, NewPart(created.model_id, part, kind=kind)
                )
                for part, kind in parts.items()
            }

        made = MadeModel(
            model_id=created.model_id,
            name=name,
            filaments=[Filament(material, colour) for material, colour in filaments],
            revisions={part: self.revise(part_id) for part, part_id in part_ids.items()},
        )

        if made.filaments:
            for part_id in part_ids.values():
                library.set_part_filaments(self.session, OWNER, part_id, made.filaments)

        if has_file:
            self._attach_file(made)

        with library.recorded_as_demo(OPENED_AT - timedelta(minutes=len(self.models))):
            library.mark_opened(self.session, made.model_id)

        self.models.append(made)

        return made

    def _attach_file(self, model: MadeModel) -> None:
        stored = library.store_file(self.session, BytesIO(uuid4().bytes))
        library.attach_file(
            self.session,
            OWNER,
            NewModelFile(
                model_id=model.model_id,
                revision_id=None,
                stored_file_id=stored.id,
                display_name=f"{model.name}.3mf",
                role=FileRole.MODEL,
            ),
        )

    def revise(self, part_id: UUID, label: str = "1") -> UUID:
        return library.add_revision(self.session, OWNER, NewRevision(part_id, label))

    def plate(
        self,
        model: MadeModel,
        number: str,
        colours: Colours,
        *parts: str,
        source: Provenance = Provenance.SLICER,
        contents: tuple[PlateContent, ...] | None = None,
    ) -> UUID:
        if contents is None:
            contents = tuple(PlateContent(model.revisions[part], 1) for part in parts or (None,))

        return imports.create_plate(
            self.session,
            OWNER,
            NewPlate(
                model_id=model.model_id,
                name=f"Plate {number}",
                contents=contents,
                channels=tuple(
                    ChannelRequirement(
                        channel, material, colour, None, None if grams is None else Decimal(grams)
                    )
                    for channel, ((material, colour), grams) in enumerate(colours.items(), start=1)
                ),
                slicer_plate_id=number,
                provenance=source,
            ),
        )

    def printed(
        self,
        model: MadeModel,
        grams: str | None,
        *,
        copies: int | None = 1,
        outcome: PrintOutcome = PrintOutcome.SUCCESS,
        copies_failed: int = 0,
        finished_at: datetime = PRINTED_AT,
    ) -> None:
        """A print from before the app, of the only part, in the model's first filament."""
        filament = model.filaments[0] if model.filaments else Filament(None, None)
        is_counted = copies is not None and outcome is PrintOutcome.SUCCESS
        library.record_imported_print(
            self.session,
            ImportedPrint(
                revision_id=model.revisions[None],
                outcome=outcome,
                finished_at=finished_at,
                material=filament.material,
                colour_name=filament.colour_name,
                grams=None if grams is None else Decimal(grams),
                copies=copies,
                copies_good=copies - copies_failed if is_counted and copies else None,
                copies_failed=copies_failed,
            ),
        )


@pytest.fixture
def made_library(session: Session, client: Any) -> MadeLibrary:
    """``client`` sets up the app's settings, so that files go to the test's own folder."""
    return MadeLibrary(session)

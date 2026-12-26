"""One model with one part and one plate, driven through the service functions."""

from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER, ActivityFilter
from filamentry.imports import decisions, service
from filamentry.imports.contracts import (
    EstimateState,
    FigureSetView,
    ImportTarget,
    ImportTargetKind,
    PlateRequirement,
)
from filamentry.imports.models import ImportRecord
from filamentry.imports.parsing.types import (
    FileContainer,
    ImportKind,
    ParsedFilament,
    ParsedFile,
    ParsedMoment,
    ParsedObject,
    ParsedPlacement,
    ParsedPlate,
    ParsedPlateObject,
)
from filamentry.imports.references import attach_reference
from filamentry.library import service as library
from tests.test_imports_figures_support import SETTINGS
from tests.test_imports_support import (
    Importer,
    channel,
    fake_reader,
    importer,
    library_notes,
    project,
)

__all__ = ["fake_reader", "importer", "library_notes"]

CURRENT = EstimateState.CURRENT
OLD = EstimateState.OLD
NOT_CONFIRMED = EstimateState.NOT_CONFIRMED
FULL_SIZE = (Decimal(1), Decimal(1), Decimal(1))
DOWN = (Decimal(0), Decimal(0), Decimal(-1))


def on(day: int, hour: int = 12) -> ParsedMoment:
    at = datetime(2026, 1, day, hour, tzinfo=UTC)

    return ParsedMoment(day=at.date(), at=at)


def three_mf(
    shape: str = "round",
    *,
    saved: ParsedMoment | None = None,
    grams: str | None = None,
    is_sliced: bool = False,
    **settings: str,
) -> ParsedFile:
    """A 3MF with one object that names every compared setting."""
    entry = ParsedPlateObject(
        key="a",
        copies=1,
        placements=(ParsedPlacement(copies=1, scale=FULL_SIZE, down=DOWN),),
        painted_supports="none",
        painted_colours="none",
        height_profile="none",
        settings={},
    )
    of_plate = ParsedPlate(
        slicer_plate_id="1",
        name="Plate 1",
        objects=(entry,),
        has_slice=grams is not None,
        channels=(channel(grams),) if grams else (),
        duration_s=3600 if grams else None,
        settings=SETTINGS | settings,
        filaments=(ParsedFilament(channel=1, material="PETG", colour_hex="#111111"),),
    )

    return project(
        of_plate,
        shape=f"whole {shape}",
        objects=(ParsedObject(key="a", name="a", fingerprint=shape, mesh_fingerprint=shape),),
        container=FileContainer.SLICED_3MF if is_sliced else FileContainer.PROJECT_3MF,
        saved_at=saved,
    )


def gcode(grams: str = "20", *, sliced: ParsedMoment | None = None, **notes: str) -> ParsedFile:
    plate = ParsedPlate(
        slicer_plate_id="1",
        has_slice=True,
        channels=(channel(grams),),
        total_grams=Decimal(grams),
        duration_s=3600,
        sliced_settings=notes,
        sliced_filaments=(ParsedFilament(channel=1, material="PETG", colour_hex="#111111"),),
        sliced_at=sliced,
    )

    return ParsedFile(kind=ImportKind.GCODE, container=FileContainer.GCODE, plates=(plate,))


def stl(shape: str) -> ParsedFile:
    mesh = three_mf(shape)

    return ParsedFile(
        kind=ImportKind.PLAIN_MESH,
        container=FileContainer.STL,
        geometry=mesh.geometry,
        objects=(ParsedObject(key="mesh", fingerprint=shape, mesh_fingerprint=shape),),
    )


@dataclass
class Story:
    """One model with one part and one plate, through the service functions."""

    importer: Importer
    factory: sessionmaker[Session]
    model_id: UUID | None = None
    files: dict[str, Any] = field(default_factory=dict)

    def file(self, name: str, parsed: ParsedFile, revision_id: UUID | None = None) -> Any:
        if revision_id is not None:
            target = ImportTarget(ImportTargetKind.REVISION, revision_id=revision_id)
        elif self.model_id is not None:
            target = ImportTarget(ImportTargetKind.MODEL, model_id=self.model_id)
        else:
            target = ImportTarget()

        record = self.importer.one(name, name.encode(), parsed, target)

        if record.question is not None and record.question["kind"] == "belongs_to":
            with self.factory() as session, session.begin():
                plate_id = self.plate.plate_id if self.model_id else None
                decisions.choose_owner_of_file(
                    session, OWNER, record.id, record.version, plate_id=plate_id
                )

            record = self.importer.record(record.id)

        self.model_id = record.model_id or self.model_id
        self.files[name] = record

        return record

    def as_new_revision(self, name: str) -> UUID:
        """The answer "A new revision", which comes into use at once."""
        record = self.files[name]
        assert record.question["kind"] == "new_revision"

        with self.factory() as session, session.begin():
            decisions.decide_revision(
                session,
                OWNER,
                record.id,
                record.version,
                decisions.RevisionAction.NEW_REVISION,
                part_ids=[UUID(one) for one in record.question["part_ids"]],
            )

        self.files[name] = self.importer.record(record.id)

        return self.revision

    def add_to_revision(self, name: str, revision_id: UUID) -> Any:
        """ "Add it to revision b" (M28.27, D2): the file is stored there and gives its shape."""
        record_id = self.files[name].id

        with self.factory() as session, session.begin():
            record = session.get_one(ImportRecord, record_id)
            record.question = None
            assert self.model_id is not None
            file_id = attach_reference(session, record, self.model_id, revision_id, OWNER)
            session.flush()
            service.shape_given(session, revision_id, file_id)

        self.files[name] = self.importer.record(record_id)

        return self.files[name]

    @property
    def plate(self) -> PlateRequirement:
        assert self.model_id is not None

        with self.factory() as session:
            [plate] = service.plates_for_model(session, self.model_id)

        return plate

    @property
    def revision(self) -> UUID:
        return self.plate.contents[0].revision_id

    @property
    def state(self) -> EstimateState | None:
        return self.plate.state.state if self.plate.state else None

    @property
    def in_use(self) -> str | None:
        """The name of the file whose figures are in use."""
        plate = self.plate
        found = next(
            (one for one in self.sets if one.summary.estimate_id == plate.estimate_id), None
        )

        if found is None:
            return None

        return next(
            (
                name
                for name, record in self.files.items()
                if record.model_file_id == found.summary.model_file_id
            ),
            found.summary.origin,
        )

    @property
    def sets(self) -> list[FigureSetView]:
        plate_id = self.plate.plate_id

        with self.factory() as session:
            return service.figure_sets(session, [plate_id])[plate_id]

    def set_of(self, name: str) -> FigureSetView:
        file_id = self.files[name].model_file_id

        return next(one for one in self.sets if one.summary.model_file_id == file_id)

    def state_of(self, name: str) -> EstimateState:
        return self.set_of(name).summary.state

    def do(self, act: Any, *args: Any, **details: Any) -> Any:
        with self.factory() as session, session.begin():
            return act(session, *args, **details)

    def tick(self, name: str) -> None:
        found = self.set_of(name)
        self.do(service.confirm_figures, OWNER, [found.summary.estimate_id], found.outcome_key)

    def use(self, revision_id: UUID) -> None:
        self.do(library.set_preferred, OWNER, revision_id, True)

    def last_entry(self, action: str) -> UUID:
        return self.last_entries(action, 1)[0]

    def last_entries(self, action: str, number: int) -> list[UUID]:
        """The newest first."""
        filters = ActivityFilter(actions=(action,))

        with self.factory() as session:
            entries, _ = activity.list_events(session, filters, limit=number)

        return [one.id for one in entries]

    def undo_last(self, action: str) -> UUID:
        undone: UUID = self.do(service.undo_event, OWNER, self.last_entry(action))

        return undone


@pytest.fixture
def story(importer: Importer, session_factory: sessionmaker[Session]) -> Iterator[Story]:
    yield Story(importer, session_factory)

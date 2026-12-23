"""An unknown filament use stays unknown once stored and summed (I263)."""

from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from filamentry.imports import service
from filamentry.imports.contracts import ChannelRequirement, PlateQuery, PlateReadiness
from filamentry.imports.parsing.document import parse_document
from filamentry.imports.parsing.types import ParseLimits
from filamentry.imports.values import total_of
from tests import parsing_samples as samples
from tests.test_imports_support import (
    Importer,
    fake_reader,
    importer,
    library_notes,
)

__all__ = ["fake_reader", "importer", "library_notes"]


@pytest.mark.postgres
def test_a_zero_with_length_is_stored_and_totalled_as_unknown(
    importer: Importer, session: Session, tmp_path: Path
) -> None:
    source = samples.one_object_project(
        tmp_path / "zero.3mf",
        {
            "Metadata/slice_info.config": samples.slice_info(
                {"1": samples.estimate("12.00", 1800, ["12.00", "0.00"])}
            )
        },
    )
    parsed = parse_document(source, source.name, tmp_path, ParseLimits())

    record = importer.one("zero.3mf", b"zero", parsed)

    (plate,) = service.plates_for_model(session, record.model_id)
    totals = service.totals_for_model(session, record.model_id)

    assert plate.total_grams is None
    assert [channel.grams for channel in plate.channels] == [Decimal(12), None]
    assert any("filament 2" in conflict for conflict in plate.conflicts)
    assert plate.readiness is PlateReadiness.PARTIAL
    assert totals.plates_without_grams == 1


@pytest.mark.postgres
def test_a_filter_ignores_a_filament_the_plate_does_not_use(
    importer: Importer, session: Session, tmp_path: Path
) -> None:
    inner = samples.estimate("12.00", 1800) + (
        '<filament id="1" type="PLA" used_g="12.00" used_m="4.0"/>'
        '<filament id="2" type="PETG" used_g="0.00" used_m="0.00"/>'
    )
    source = samples.one_object_project(
        tmp_path / "unused.3mf", {"Metadata/slice_info.config": samples.slice_info({"1": inner})}
    )
    parsed = parse_document(source, source.name, tmp_path, ParseLimits())
    importer.one("unused.3mf", b"unused", parsed)

    result = service.find_plates(session, PlateQuery(material="PETG", max_grams=Decimal(50)))

    assert (result.matching, result.missing_estimate) == ((), ())


@pytest.mark.postgres
def test_some_known_grams_without_a_time_are_a_partial_estimate(
    importer: Importer, session: Session, tmp_path: Path
) -> None:
    inner = (
        '<filament id="1" used_g="12.00" used_m="4.0"/>'
        '<filament id="2" used_g="0.00" used_m="3.0"/>'
    )
    source = samples.one_object_project(
        tmp_path / "some.3mf", {"Metadata/slice_info.config": samples.slice_info({"1": inner})}
    )
    parsed = parse_document(source, source.name, tmp_path, ParseLimits())

    record = importer.one("some.3mf", b"some", parsed)

    (plate,) = service.plates_for_model(session, record.model_id)

    assert parsed.estimate_tool is not None
    assert plate.readiness is PlateReadiness.PARTIAL


def test_channels_that_are_all_unused_do_not_add_up_to_a_total_of_zero() -> None:
    unused = ChannelRequirement(
        channel=1, material=None, colour_name=None, colour_hex=None, grams=Decimal(0)
    )

    assert total_of(None, [unused]) is None

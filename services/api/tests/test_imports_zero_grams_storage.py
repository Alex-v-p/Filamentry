"""An unknown filament use stays unknown once stored and summed (I263)."""

from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from filamentry.imports import service
from filamentry.imports.contracts import ChannelRequirement, PlateReadiness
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
                {"1": samples.estimate("0.00", 1800, ["0.00"])}
            )
        },
    )
    parsed = parse_document(source, source.name, tmp_path, ParseLimits())

    record = importer.one("zero.3mf", b"zero", parsed)

    (plate,) = service.plates_for_model(session, record.model_id)
    totals = service.totals_for_model(session, record.model_id)

    assert (plate.total_grams, plate.channels[0].grams) == (None, None)
    assert plate.readiness is PlateReadiness.PARTIAL
    assert totals.plates_without_grams == 1


def test_channels_that_are_all_unused_do_not_add_up_to_a_total_of_zero() -> None:
    unused = ChannelRequirement(
        channel=1, material=None, colour_name=None, colour_hex=None, grams=Decimal(0)
    )

    assert total_of(None, [unused]) is None

"""Small cases of the review: blank names, accents, a print without a printer, a file being read."""

import dataclasses
from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy.orm import Session

from filamentry.catalogue import service as catalogue
from filamentry.catalogue.address import CatalogueView
from filamentry.core.signals import SignalState
from filamentry.imports import service as imports
from filamentry.imports.contracts import ModelFileFacts
from filamentry.imports.schemas import ChannelIn
from filamentry.printer import service as printer
from filamentry.printer.contracts import PrintEnd
from tests.test_catalogue_support import MadeLibrary, made_library
from tests.test_catalogue_waiting import set_waiting, waiting

__all__ = ["made_library"]

pytestmark = pytest.mark.postgres


def test_a_material_of_only_spaces_is_unknown() -> None:
    channel = ChannelIn(channel=1, material="   ", colour_name="\u200b")

    assert (channel.material, channel.colour_name) == (None, None)


def test_the_gram_filter_compares_names_like_the_other_filters(
    made_library: MadeLibrary, session: Session
) -> None:
    model = made_library.add("Box", (" PETG ", "Crème"))
    made_library.plate(model, "1", {(" PETG ", "Crème"): "10"})
    view = CatalogueView(materials=("PETG",), colours=("creme",), max_grams=Decimal(20))

    assert [row.model.name for row in catalogue.grams(session, view).matches] == ["Box"]


def test_a_running_print_without_a_printer_is_on_the_tile(
    made_library: MadeLibrary, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    box = made_library.add("Box")
    running = dataclasses.replace(waiting(box.revisions[None]), end=PrintEnd.RUNNING, ended_by=None)
    set_waiting(monkeypatch, running)
    monkeypatch.setattr(printer, "active_attempts", lambda session: [])

    [facts] = catalogue.facts(session, [box.model_id])

    assert facts.prints.value is not None and facts.prints.value.running is not None
    assert facts.prints.value.running.progress_pct.state is SignalState.UNKNOWN


def test_the_delete_dialog_knows_that_a_file_is_still_being_read(
    made_library: MadeLibrary, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    box = made_library.add("Box")
    read = imports.model_facts

    def being_read(session: Session, model_ids: list[UUID]) -> dict[UUID, ModelFileFacts]:
        facts = read(session, model_ids)

        return {
            one: dataclasses.replace(found, is_being_added=True) for one, found in facts.items()
        }

    monkeypatch.setattr(imports, "model_facts", being_read)

    refusal = catalogue.deletion_of(session, box.model_id).refusal

    assert refusal is not None and refusal.code == "being_added"

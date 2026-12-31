"""I428: a print that waits for confirmation is found by "Printed on" under its printer."""

import pytest
from sqlalchemy.orm import Session

from filamentry.catalogue import service as catalogue
from filamentry.catalogue.address import CataloguePage
from filamentry.library.contracts import NOT_PRINTED, UNKNOWN
from tests.filament_scene import enclosure_scene
from tests.test_catalogue_support import BLACK, MadeLibrary, made_library

__all__ = ["made_library"]

pytestmark = pytest.mark.postgres


def shown(session: Session, **filters: object) -> list[str]:
    found = catalogue.list_models(session, CataloguePage.model_validate(filters))

    return [model.name for model in found.items]


def test_an_observed_print_that_waits_is_found_under_its_printer(
    made_library: MadeLibrary, session: Session
) -> None:
    box = made_library.add("Names box", BLACK)
    scene = enclosure_scene(session)
    attempt = scene.end(
        scene.start_print(
            "Names box", 1, plate_id=made_library.plate(box, "1", {("PETG", "Black"): "5"})
        )
    )

    assert not attempt.usage_confirmed
    assert shown(session, printers=["Workshop printer"]) == ["Names box"]
    assert shown(session, printers=[UNKNOWN]) == []
    assert shown(session, printers=[NOT_PRINTED]) == []

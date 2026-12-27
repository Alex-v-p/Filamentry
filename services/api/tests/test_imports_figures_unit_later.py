"""Files that come after the STL got its unit, through the adding page (E23 of docs/design/D3.md).

The other program rounds the corners a little differently, so only the exact comparison tells that
the shape is the same. The files are real, and so is the process that compares them.
"""

from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import select

import filamentry.modules  # noqa: F401 - the listeners between the modules
from filamentry.activity.contracts import OWNER
from filamentry.imports.models import ImportRecord, Shape
from filamentry.imports.parsing.reader import read_file as really_read
from filamentry.library import service as library
from filamentry.library.contracts import SizeUnit, UnitSave
from filamentry.library.models import Revision
from tests.parsing_samples import mesh, placed_model
from tests.test_imports_drafts_support import Incoming, fake_reader, incoming
from tests.test_imports_figures_unit_stored import (
    LARGE_AGAIN,
    SMALL,
    Block,
    as_3mf,
    block_points,
    read_block,
)

__all__ = ["fake_reader", "incoming"]
pytestmark = pytest.mark.postgres


AS_DRAWN = "1 0 0 0 1 0 0 0 1 0 0 0"


@dataclass
class SleeveInInches:
    """A model with an STL of 1 x 0.5 x 0.5, which the owner said is in inches."""

    incoming: Incoming
    tmp_path: Path
    model_id: str
    revision_id: UUID

    def drop(
        self,
        name: str,
        size: tuple[float, float, float],
        *,
        placed: str = AS_DRAWN,
        **details: Any,
    ) -> dict[str, Any]:
        """A 3MF with a block of this size, as the adding page shows it."""
        points, faces = block_points(size)
        block_mesh = mesh([tuple(one) for one in points], faces)
        # Equal blocks made within two seconds, the step of zip times, would be the same file.
        resources = f'<!-- {name} --><object id="1">{block_mesh}</object>'
        path = placed_model(self.tmp_path / name, resources, [(1, placed)])
        block = Block(path.read_bytes(), really_read(path, name, self.tmp_path / f"{name}-out"))

        return _drop(self.incoming, name, block.content, as_3mf(block, **details))

    @property
    def plate(self) -> dict[str, Any]:
        [plate] = self.incoming.plates(self.model_id).values()

        return plate


def _drop(incoming: Incoming, name: str, content: bytes, parsed: Any) -> dict[str, Any]:
    answer = incoming.send(name, parsed, content=content)
    assert answer.status_code == 201, answer.text
    incoming.read()

    return incoming.get(answer.json()["id"])


@pytest.fixture
def sleeve(incoming: Incoming, tmp_path: Path) -> SleeveInInches:
    block = read_block(tmp_path, "sleeve", SMALL)
    page = _drop(incoming, "sleeve.stl", block.content, block.parsed)
    page = incoming.say(page, belongs_to={"kind": "new_model"})
    model_id = incoming.added(page)["model_id"]

    with incoming.factory() as session, session.begin():
        [revision] = session.scalars(select(Revision)).all()
        [record] = session.scalars(select(ImportRecord)).all()
        assert record.added_at is not None
        # The message right after adding it is gone, and with it the undo.
        record.added_at -= timedelta(minutes=1)
        save = UnitSave(version=revision.version, choice=SizeUnit.INCH)
        library.set_unit(session, OWNER, revision.id, save)
        revision_id = revision.id

    incoming.read()

    return SleeveInInches(incoming, tmp_path, model_id, revision_id)


def test_the_shape_in_inches_is_noted_with_its_size_and_file(sleeve: SleeveInInches) -> None:
    with sleeve.incoming.factory() as session:
        [record] = session.scalars(select(ImportRecord)).all()
        noted = session.scalars(select(Shape).order_by(Shape.longest_mm)).all()

    sizes = [(one.shortest_mm, one.middle_mm, one.longest_mm) for one in noted]
    in_inches = (Decimal("12.7"), Decimal("12.7"), Decimal("25.4"))
    assert sizes == [(Decimal("0.5"), Decimal("0.5"), Decimal(1)), in_inches]
    assert {one.stored_file_id for one in noted} == {record.stored_file_id}
    assert {one.file_name for one in noted} == {"sleeve.stl"}


@pytest.mark.parametrize(("name", "is_sliced"), [("export.3mf", False), ("export.gcode.3mf", True)])
def test_a_later_file_of_the_size_in_inches_has_the_same_shape(
    sleeve: SleeveInInches, name: str, is_sliced: bool
) -> None:
    page = sleeve.drop(name, LARGE_AGAIN, is_sliced=is_sliced, grams="20")

    question = page["next_question"]
    assert question is not None
    assert question["code"] == "same_shape"
    assert question["suggested"]["revision_id"] == str(sleeve.revision_id)

    added = sleeve.incoming.added(sleeve.incoming.say(page, belongs_to=question["suggested"]))
    plate = sleeve.plate
    assert added["model_id"] == sleeve.model_id
    assert (plate["state"]["state"], plate["total_grams"]) == ("current", "20")
    # A sliced file never is the project.
    assert (plate["project"] is None) == is_sliced


def test_a_later_file_of_the_size_in_mm_has_another_shape(sleeve: SleeveInInches) -> None:
    page = sleeve.drop("export.3mf", SMALL, grams="20")

    question = page["next_question"]
    assert question is None or question["code"] != "same_shape"


def test_an_object_that_a_3mf_scales_is_known_by_its_shape_as_placed(
    sleeve: SleeveInInches,
) -> None:
    """The unit of an STL says nothing about it, and its mesh alone is another size."""
    double = "2 0 0 0 2 0 0 0 2 0 0 0"
    size = (30.0, 20.0, 10.0)
    first = sleeve.drop("block.3mf", size, placed=double, grams="20")
    model_id = sleeve.incoming.added(sleeve.incoming.say(first, belongs_to={"kind": "new_model"}))[
        "model_id"
    ]
    again = sleeve.drop("block-again.3mf", size, placed=double, grams="21")
    as_drawn = sleeve.drop("block-small.3mf", size, grams="22")

    assert again["next_question"]["code"] == "same_shape"
    assert again["next_question"]["suggested"]["model_id"] == model_id
    question = as_drawn["next_question"]
    assert question is None or question["code"] != "same_shape"

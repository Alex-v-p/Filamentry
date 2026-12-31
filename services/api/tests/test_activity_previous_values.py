"""Activity words for an estimate and part name entered for the first time."""

from uuid import uuid4

from filamentry.activity.contracts import OWNER, LinkedItem
from filamentry.activity.sentences import write
from filamentry.imports.history_text import PlateChange, estimate_entered
from filamentry.library.history_parts_text import field_line
from filamentry.library.history_text import FieldChange
from tests.test_activity_sentences_support import written_out


def test_a_first_estimate_says_the_previous_estimate_was_unknown() -> None:
    model = LinkedItem("model", uuid4(), "Synthetic enclosure")
    plate = LinkedItem("plate", uuid4(), "Plate 1")
    change = PlateChange(plate, "unknown", "at least 12.70 g, 52 min")
    words = estimate_entered(OWNER, model, change)

    assert words.detail is not None
    assert written_out(write(words.detail, 500).parts) == (
        "Previous estimate unknown. Now at least 12.70 g, 52 min."
    )


def test_a_first_part_name_says_the_part_was_unnamed() -> None:
    part = LinkedItem("part", uuid4(), "Clip test")
    text = field_line(part, FieldChange("name", None, "Clip test"))

    assert written_out(write(text, 500).parts) == "[Clip test]: No previous name. Now Clip test."

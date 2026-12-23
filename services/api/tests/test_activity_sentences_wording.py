"""From the template a module writes to typed parts, without a database."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest

from filamentry.activity import sentences
from filamentry.activity.contracts import (
    OWNER,
    AcceptedTagPart,
    ActivityEvent,
    LinkedItem,
    LinkPart,
    NamePart,
    SuggestedTagPart,
    TextPart,
    Wording,
)
from filamentry.activity.sentences import DETAIL_LIMIT, NAME_LIMIT, SENTENCE_LIMIT, write
from filamentry.core.ids import new_id
from tests.test_activity_sentences_support import written_out

COMB = LinkedItem("model", new_id(), "Cable comb")
WHITE = LinkedItem("spool", new_id(), "White", code="W-02")
BLACK = LinkedItem("spool", new_id(), "Black A", code="B-04")


def _reads(wording: Wording) -> str:
    return written_out(write(wording, SENTENCE_LIMIT).parts)


def test_a_template_becomes_typed_parts_with_the_names_of_that_moment() -> None:
    written = write(t"Renamed {NamePart('Comb')} to {COMB}", SENTENCE_LIMIT)

    assert written.parts == [
        TextPart("Renamed "),
        NamePart("Comb"),
        TextPart(" to "),
        LinkPart("model", COMB.id, "Cable comb"),
    ]
    assert written.items == [COMB]


def test_tags_and_lists_read_as_on_the_boards() -> None:
    suggested = [SuggestedTagPart("cable"), SuggestedTagPart("desk")]
    reserved = [t"174 g {BLACK}", t"565 g {WHITE}"]
    three = [COMB, "Clip", "Hook"]

    assert _reads(t"Suggested the tags {suggested}") == "Suggested the tags ?cable? ?desk?"
    assert _reads(t"Added the tag {AcceptedTagPart('desk')}") == "Added the tag #desk#"
    assert _reads(t"Reserved {739:,} g: {reserved}.") == (
        "Reserved 739 g: 174 g [Black A B-04] and 565 g [White W-02]."
    )
    assert _reads(t"Accepted the plan for {three}") == (
        "Accepted the plan for [Cable comb], Clip and Hook"
    )


@pytest.mark.parametrize("name", ["<b>Comb</b>", "{model} {0}", "100% “x” & \\n", "Kabelgoot é 🧵"])
def test_a_name_with_special_characters_stays_a_name(name: str) -> None:
    written = write(t"Added {LinkedItem('model', COMB.id, name)}", SENTENCE_LIMIT)

    assert written.parts == [TextPart("Added "), LinkPart("model", COMB.id, name)]


@pytest.mark.parametrize("value", [None, Decimal("1.5"), 1.5, True, [], {"a": 1}])
def test_a_value_that_is_not_worded_is_refused(value: Any) -> None:
    with pytest.raises((TypeError, ValueError)):
        write(t"Weighed {value}", SENTENCE_LIMIT)


@pytest.mark.parametrize(
    "piece",
    [COMB, TextPart("a"), LinkPart("model", COMB.id, "a"), NamePart("a"), SuggestedTagPart("a")],
    ids=lambda piece: type(piece).__name__,
)
def test_an_f_string_written_for_a_template_fails(piece: Any) -> None:
    with pytest.raises(TypeError):
        f"Weighed {piece}"

    with pytest.raises(TypeError):
        str(piece)

    assert type(piece).__name__ in repr(piece)


@pytest.mark.parametrize(
    "wording",
    [
        t"Weighed {None!s}",
        t"Weighed {None:>5}",
        t"Weighed {True!s}",
        t"Weighed {COMB!r}",
        t"Weighed {t'{COMB}'!s}",
    ],
    ids=["none", "none-with-width", "bool", "item", "template"],
)
def test_formatting_does_not_get_around_what_is_refused(wording: Wording) -> None:
    with pytest.raises(TypeError):
        write(wording, SENTENCE_LIMIT)


@pytest.mark.parametrize(
    "wording",
    [
        "",
        " ",
        t"Weighed {LinkedItem('spool', WHITE.id, 'White')}",
        t"Added {LinkedItem('model', COMB.id, None)}",
        t"Renamed {NamePart('')} to {COMB}",
    ],
)
def test_a_text_without_what_it_needs_is_refused(wording: Wording) -> None:
    with pytest.raises(ValueError):
        write(wording, SENTENCE_LIMIT)


def test_an_event_has_either_a_sentence_or_a_summary() -> None:
    with pytest.raises(ValueError):
        ActivityEvent(OWNER, "model.added", "model", COMB.id)

    with pytest.raises(ValueError):
        ActivityEvent(OWNER, "model.added", "model", COMB.id, "Added.", sentence=t"Added {COMB}")


def test_a_long_name_is_shortened_and_the_sentence_goes_on() -> None:
    long = LinkedItem("model", COMB.id, "x" * 1000)

    [_, link, rest] = write(t"Added {long} again", SENTENCE_LIMIT).parts

    assert len(link.plain) == NAME_LIMIT
    assert rest == TextPart(" again")


def test_long_text_is_cut_off_but_every_item_is_kept() -> None:
    models = [LinkedItem("model", new_id(), f"Model {number}") for number in range(500)]

    written = write(t"{models}", DETAIL_LIMIT)

    assert len(written.plain) <= DETAIL_LIMIT
    assert written.plain.endswith("…")
    assert len(written.items) == 500
    assert len(write("x" * 5000, SENTENCE_LIMIT).plain) == SENTENCE_LIMIT


def test_unknown_values_and_counts_are_worded() -> None:
    assert _reads(sentences.old_to_new(None, "15.00 g")) == "Unknown to 15.00 g"
    assert _reads(t"Slot 2: {sentences.old_to_new(BLACK, WHITE)}.") == (
        "Slot 2: [Black A B-04] to [White W-02]."
    )
    assert sentences.counted(1, "picture") == "1 picture"
    assert sentences.counted(1200, "copy", "copies") == "1,200 copies"
    assert len(sentences.shortened("word " * 100)) <= 80
    assert sentences.change("22", "24", "g") == {"from": "22", "to": "24", "unit": "g"}


@pytest.mark.parametrize(
    ("grams", "text"),
    [("12.700", "12.7 g"), ("1209", "1,209 g"), ("0.005", "0.005 g"), ("-20.0", "−20 g")],
)
def test_an_amount_is_never_rounded(grams: str, text: str) -> None:
    assert sentences.amount(Decimal(grams)) == text


def test_a_moment_is_local_and_names_another_year(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sentences, "utc_now", lambda: datetime(2026, 7, 1, tzinfo=UTC))

    assert sentences.moment(datetime(2026, 1, 13, 19, 14, tzinfo=UTC)) == "13 January, 20:14"
    # Already the new year in Brussels.
    assert sentences.moment(datetime(2025, 12, 31, 23, 30, tzinfo=UTC)) == "1 January, 00:30"
    assert sentences.moment(datetime(2025, 6, 2, 8, 5, tzinfo=UTC)) == "2 June 2025, 10:05"

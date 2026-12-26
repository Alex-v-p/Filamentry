"""Which typed word finds which word (D1, "What counts as a word")."""

import pytest

from filamentry.core.errors import InvalidInputError
from filamentry.library.matching import corrected, is_match, ranges_of
from filamentry.library.text import clean_label, search_terms, words


@pytest.mark.parametrize(
    ("term", "word"),
    [
        ("cab", "cable"),
        ("kabel", "netwerkkabel"),
        ("cables", "cable"),
        ("cable", "cables"),
        ("printing", "printed"),
        ("doosjes", "doos"),
        ("platen", "plat"),
        ("kabels", "netwerkkabel"),
    ],
)
def test_a_word_is_found(term: str, word: str) -> None:
    assert is_match(term, word)


@pytest.mark.parametrize(
    ("term", "word"),
    [
        # Inside a word only from four letters.
        ("bel", "kabel"),
        # Four letters keep their ending.
        ("ring", "rack"),
        # A number is that number.
        ("25", "250"),
        ("cable", "cab"),
    ],
)
def test_a_word_is_not_found(term: str, word: str) -> None:
    assert not is_match(term, word)


@pytest.mark.parametrize(
    ("term", "expected"),
    [
        ("ethernt", "ethernet"),
        ("ehternet", "ethernet"),
        ("ethrnte", None),  # 7 letters: one mistake
        ("etherntte", "ethernet"),  # 9 letters: two
        ("eth", None),
        ("2500", None),
    ],
)
def test_typing_mistakes(term: str, expected: str | None) -> None:
    assert corrected(term, {"ethernet", "2501", "eta"}) == expected


def test_words_that_say_nothing_are_left_out_unless_there_is_nothing_else() -> None:
    assert search_terms("the thing that goes through de muur") == ["muur"]
    assert search_terms("the thing") == ["the", "thing"]
    assert search_terms("25mm") == search_terms("25 mm") == ["25", "mm"]


@pytest.mark.parametrize("text", ["Sleéve 25mm", "Slee\u0301ve 25 MM"])
def test_a_found_word_is_marked_where_it_stands(text: str) -> None:
    assert words(text) == ["sleeve", "25", "mm"]

    [name, number] = ranges_of(text, {"sleeve", "25"})

    assert text[name.start : name.end] == text.split()[0]
    assert text[number.start : number.end] == "25"


@pytest.mark.parametrize("name", ["", "  ", "\u200b", "\u3164 \u200d"])
def test_a_name_that_shows_nothing_is_refused(name: str) -> None:
    with pytest.raises(InvalidInputError):
        clean_label(name, "A name")


def test_a_name_is_kept_as_typed_on_one_line() -> None:
    assert clean_label(" Drive \n rail 👩\u200d🔧 ", "A name") == "Drive rail 👩\u200d🔧"

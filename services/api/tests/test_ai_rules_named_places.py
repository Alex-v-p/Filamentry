"""What a model may write itself (D8, "What counts as a number") and what only the app fills in."""

import pytest

from filamentry.ai.named_places import Place, TextProblem, check_text, has_only_known_numbers

PLACES = ("size", "grams", "spool", "model", "count", "date")
NAMES = ("Split Ethernet sleeve", "Cable comb, 7 slots", "White W-02")


def problems(text: str) -> set[TextProblem]:
    return set(check_text(text, places=PLACES, known_names=NAMES).problems)


def test_the_app_fills_in_every_value() -> None:
    checked = check_text("The {model} needs {grams} of {spool}.", places=PLACES, known_names=NAMES)

    assert checked.is_usable
    assert Place("grams") in checked.parts

    values = {"model": "Split {size} sleeve", "grams": "12.7 g", "spool": "Black A B-04"}

    # A name with braces is only a name: it is not filled in again.
    assert checked.fill(values) == "The Split {size} sleeve needs 12.7 g of Black A B-04."


@pytest.mark.parametrize(
    "text",
    [
        "There were three prints of this model.",
        "It printed twice.",
        "It fits on both.",
        "There are a dozen of them.",
        "There are a couple of prints.",
        "It used half of the spool.",
        "The second print was fine.",
        "This is the 1st print.",
        "It is 14 g.",
        "It was twenty-five of them.",
        "It was twentyfive of them.",
        "It took two-thirds of the spool.",
        "It is ½ of the spool.",
        "It is of size ².",
        "It is part Ⅳ of the model.",
        "It is part IV of the model.",
        "It is part V.",
        "It is ٣ of them.",
        "It is ３ of them.",
        "It is the ｔｗｏ of them.",
        "It is thréé of them.",
        "There are zero prints.",
        "It has {count} hundred prints.",
        "TWO prints did fit.",
        "It's the two‐three of them.",
        "It has a trillion prints.",
        "It is a quadruple print.",
        "It took some sevenths of the spool.",
        "It is off by hundredths.",
    ],
)
def test_a_number_of_the_model_itself_is_refused(text: str) -> None:
    assert TextProblem.NUMBER in problems(text)


@pytest.mark.parametrize(
    "text",
    [
        "Only one print is known.",
        "It printed once.",
        "It is a two-part design.",
        "It is the second-hand one.",
        "None of the prints failed.",
        "Most of the prints did fit.",
        "All of them did fit.",
        "The part I printed is known.",
        "The often used network cable fits in it.",
        "It has {count} prints, and the {model}'s size is {size}.",
        "It is small ({size}).",
        "Weigh it after the print.",
        "It may still be printing.",
        "May it fit?",
        "It takes seconds.",
        "{grams} per plate.",
        "Compatible brackets.",
    ],
)
def test_words_that_are_no_number_pass(text: str) -> None:
    assert problems(text) == set()


def test_a_number_inside_a_value_is_allowed() -> None:
    checked = check_text("Its tag is {tag}.", places=["tag"])

    assert checked.fill({"tag": "25 mm"}) == "Its tag is 25 mm."


@pytest.mark.parametrize(
    "text",
    [
        "It needs -{grams} of it.",
        "It needs {grams}.{size} of it.",
        "It needs {count}{count} of it.",
        "It needs {grams}kg of it.",
        "It needs {grams of it.",
        "It needs {Grams} of it.",
        "It needs {{grams}} of it.",
        "It needs {grams}/{count} of it.",
    ],
)
def test_nothing_may_change_the_value_in_a_place(text: str) -> None:
    assert TextProblem.BROKEN_PLACE in problems(text)


def test_a_place_that_was_not_offered_is_refused() -> None:
    assert problems("It was done by {owner}.") == {TextProblem.UNKNOWN_PLACE}


@pytest.mark.parametrize(
    "text",
    [
        "The Split Ethernet sleeve is the closest one.",
        "The split  ethernet-sleeve is the closest one.",
        "Weigh White W-02 after it.",
    ],
)
def test_a_name_from_the_library_outside_a_place_is_refused(text: str) -> None:
    assert TextProblem.NAME in problems(text)


def test_a_part_of_a_name_is_an_ordinary_word() -> None:
    assert problems("It is a sleeve for the network cable.") == set()


@pytest.mark.parametrize(
    "text",
    [
        'You said "it fits" of it.',
        "You said “it fits” of it.",
        "You said ‘it fits’ of it.",
        "You said 'it fits' of it.",
        "You said «it fits» of it.",
    ],
)
def test_a_quotation_is_refused(text: str) -> None:
    assert TextProblem.QUOTATION in problems(text)


def test_an_apostrophe_is_no_quotation() -> None:
    assert problems("It isn't known, and the prints' sizes don't match.") == set()


@pytest.mark.parametrize(
    "text", ["It was made in January.", "It fits since May.", "It failed yesterday."]
)
def test_a_date_of_the_model_itself_is_refused(text: str) -> None:
    assert problems(text) == {TextProblem.DATE}


@pytest.mark.parametrize(
    "text",
    [
        "De huls past goed om de kabel.",
        "Die Hülse passt gut um das Kabel.",
        "Le manchon est pour le câble.",
        "It fits. Maar dat is niet zeker.",
        "Это подходит.",
        "Halterung Netzwerkkabel Wanddurchführung Büro",
        "Halterung Netzwerkkabel. Wanddurchführung Büro.",
        "Houder voor kabel.",
    ],
)
def test_another_language_is_refused(text: str) -> None:
    assert TextProblem.NOT_ENGLISH in problems(text)


def test_a_description_full_of_nouns_is_still_english() -> None:
    text = "A wall-mounted bracket holding hard drives inside a server rack."

    assert problems(text) == set()


@pytest.mark.parametrize("text", ["It fits <b>well</b>.", "It f\u200bits.", "It fits = good."])
def test_markup_and_invisible_characters_are_refused(text: str) -> None:
    assert TextProblem.ODD_CHARACTER in problems(text)


def test_an_empty_text_is_refused() -> None:
    assert TextProblem.EMPTY in problems("  ")


def test_an_unusable_text_gives_nothing_to_show() -> None:
    checked = check_text("It is 14 g.", places=PLACES)

    assert checked.parts == ()

    with pytest.raises(ValueError, match="can't be used") as refused:
        checked.fill({})

    assert "14" not in str(refused.value)


@pytest.mark.parametrize(
    ("tag", "is_known"),
    [
        ("cable management", True),
        ("two-part", True),
        ("25 mm", True),
        ("25mm", True),
        ("25", True),
        ("25 g", False),
        ("30 mm", False),
        ("two halves", True),
        ("three halves", False),
        ("7 slots", True),
        ("seven slots", True),
        ("eight slots", False),
        ("½ inch", False),
        ("both sides", False),
        ("12.7 g", True),
        ("12,7 g", True),
        ("12 g", False),
        ("25-mm", True),
        ("25-cm", False),
        ("seven-cm", False),
        ("two-in-one", True),
        ("25 kilo", False),
        ("25-kilo", False),
        ("25%", False),
        ("0.125 mm", True),
        ("1 g", False),
        ("1000 g", False),
        ("1,000 g", False),
        ("1.000.000", False),
        ("000", False),
    ],
)
def test_an_ai_tag_only_has_numbers_that_are_on_the_model(tag: str, is_known: bool) -> None:
    model_texts = (
        "Sleeve in two halves",
        "25 mm",
        "Cable comb, 7 slots",
        "12.7 g",
        "0.125 mm",
        "1,000 g",
    )

    assert has_only_known_numbers(tag, model_texts) is is_known

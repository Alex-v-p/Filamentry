"""Text of a model in which the app fills in every number, date and name (D8). No I/O.

A model writes "It took {grams} of {spool}." and never sees the values. A text with a number, a
date or a name of its own can't be used: no part of it may be shown, stored or logged.
"""

import re
import unicodedata
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

_PLACE = re.compile(r"\{([a-z][a-z0-9_]*)\}")
_WORD = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)*")
_HYPHENATED = re.compile(r"[^\W\d_]+(?:-[^\W\d_]+)*")
_SENTENCE_END = re.compile(r"[.!?]+(?=\s|$)")

# Next to a place only space and ordinary punctuation: "-{grams}", "{a}.{b}" or "{count}0" would
# turn the value of the app into another one.
_BEFORE_PLACE = re.compile(r"(?:^|[\s(])$")
_AFTER_PLACE = re.compile(r"^(?:['’]s\b|[.,;:!?)]*(?:\s|$))")

_PUNCTUATION = frozenset(".,;:!?…()'’-–—/&")
_DOUBLE_QUOTES = frozenset('"“”„‟«»‹›‘‚‛`')
_SINGLE_QUOTE_OPENS = re.compile(r"(?:^|[\s(])['’](?=\w)")


def _words(text: str) -> list[str]:
    return text.split()


_UNITS = _words(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
    "fifteen sixteen seventeen eighteen nineteen"
)
_TENS = _words("twenty thirty forty fifty sixty seventy eighty ninety")
_CARDINALS = {
    **{word: value for value, word in enumerate(_UNITS)},
    **{word: 20 + 10 * position for position, word in enumerate(_TENS)},
}
_ORDINALS = _words(
    "first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth "
    "thirteenth fourteenth fifteenth sixteenth seventeenth eighteenth nineteenth twentieth "
    "thirtieth fortieth fiftieth sixtieth seventieth eightieth ninetieth hundredth thousandth "
    "millionth billionth"
)
# "Two thirds". "Seconds" are a time, not a fraction.
_FRACTIONS = [f"{ordinal}s" for ordinal in _ORDINALS if ordinal not in ("first", "second")]
_OTHER_AMOUNTS = _words(
    "hundred hundreds thousand thousands million millions billion billions trillion "
    "trillions tens dozen dozens twice thrice both half halves quarter quarters couple pair pairs "
    "double triple quadruple quintuple"
)
_UNIT = r"(?:mm|cm|m|um|inch|in|ft|g|kg|ml|l|h|min|v|w|tb|gb)"
# "25-mm" and "three-cm", but not "two-in-one".
_HYPHEN_BEFORE_UNIT = re.compile(rf"-(?={_UNIT}(?![\w-]))")
# A number in a name or tag, with its unit or else the word or sign behind it, which may be a unit
# that isn't known here. "<0.5>" stands for a sign such as ½.
_NUMBER_IN_NAME = re.compile(
    r"(?:(?P<digits>\d+(?:[.,]\d+)*)|<(?P<sign>[\d.e+-]+)>|(?P<word>[^\W\d_]+(?:-[^\W\d_]+)*))"
    rf"(?:\s*(?P<unit>{_UNIT})\b|(?=[\s-]*(?P<behind>[^\W\d_]+|[%°\"'′])))?"
)
# "1,000" is a thousand or one, and "1.2.3" is no amount at all.
_AMBIGUOUS_DIGITS = re.compile(r"[1-9]\d*[.,]\d{3}|\d+(?:[.,]\d+){2,}")
# "One" and "once" pass; "none", "all" and "most" are no numbers.
_NUMBER_WORDS = frozenset({*_CARDINALS, *_ORDINALS, *_FRACTIONS, *_OTHER_AMOUNTS} - {"one"})
_LONGEST_FIRST = sorted({*_NUMBER_WORDS, "one"}, key=len, reverse=True)
_NUMBERS_GLUED = re.compile(f"(?:{'|'.join(_LONGEST_FIRST)})+")

_ROMAN = re.compile(r"(?=[ivx]{2})x{0,3}(?:ix|iv|v?i{0,3})", re.IGNORECASE)
# "Part V" and "part I", but not "the part I printed".
_NUMBERED_THING = re.compile(
    r"\b(?i:part|plate|version|revision|step|chapter|type|mark|model|print|spool)\s+"
    r"(?:[VX]\b|I\b(?!\s+[a-z]))"
)

_DATE_WORDS = frozenset(
    _words(
        "january february april june july august september october november december monday "
        "tuesday wednesday thursday friday saturday sunday yesterday today tomorrow tonight"
    )
)
# These are also ordinary words, so only with a capital inside a sentence.
_CAPITAL_DATE_WORDS = frozenset({"March", "May"})

# ASSUMPTION(answer-language): English is recognised by its most common words, and by few common
# words of the languages a local model is most likely to fall back to.
_ENGLISH = frozenset(
    _words(
        "a about above after again all almost also an and another any are as at be because been "
        "before below between but by can cannot can't could did didn't do does doesn't don't each "
        "else enough every fits few for from had has have here how i if in into is isn't it it's "
        "its know known last left less look looks may might more most much need needed needs never "
        "newer newest no none not nothing now of often on once one only or other out over same see "
        "should since so some still than that that's the their them then there these they this "
        "those to too under unknown until up used uses using was wasn't weigh were what when where "
        "whether which while who why will with without won't would yet you your black cable "
        "closest colour confirmed design estimate fails fit fitted made match matches model models "
        "part parts plate plates print printed prints revision revisions size sizes small spool "
        "spools tag tags version versions white"
    )
)
# Without "per", which is as common in English as in Italian.
_OTHER_LANGUAGES = frozenset(
    _words(
        "aan als bij dat deze dit een en er geen het hij ik je maar met naar niet nog om ook te "
        "van voor waar wel werd wij wordt zijn zonder aber auch auf aus bei das dem den der ein "
        "eine einen für ist kein keine mit nach nicht oder sich sie sind und von war wird zu au "
        "aux avec ce cette dans des du elle est et il la le les mais ne nous ou par pas pour que "
        "qui sont sur un une con del el en es esta este la las lo los para pero por que se sin su "
        "una y che di gli il non più sono"
    )
)
_MIN_WORDS_TO_JUDGE = 4
# Low, because a description is mostly nouns.
_MIN_ENGLISH_SHARE = 0.15


class TextProblem(StrEnum):
    """Why a text can't be used. A code only: the text itself stays out of logs and errors."""

    EMPTY = "empty"
    NUMBER = "number"
    DATE = "date"
    NAME = "name"
    QUOTATION = "quotation"
    UNKNOWN_PLACE = "unknown_place"
    BROKEN_PLACE = "broken_place"
    ODD_CHARACTER = "odd_character"
    NOT_ENGLISH = "not_english"


@dataclass(frozen=True)
class Place:
    name: str


@dataclass(frozen=True)
class CheckedText:
    """Either the parts of a text that can be used, or the reasons why it can't."""

    parts: tuple[str | Place, ...]
    problems: frozenset[TextProblem]

    @property
    def is_usable(self) -> bool:
        return not self.problems

    def fill(self, values: Mapping[str, str]) -> str:
        """The finished text. A value is put in as it is, also when it has braces of its own."""
        if self.problems:
            raise ValueError("This text can't be used.")

        return "".join(part if isinstance(part, str) else values[part.name] for part in self.parts)


def check_text(text: str, *, places: Iterable[str], known_names: Iterable[str] = ()) -> CheckedText:
    """``places`` were offered to the model. ``known_names`` are names from the library."""
    text = unicodedata.normalize("NFC", text).strip()
    parts = tuple(_parts(text))
    outside = [part for part in parts if isinstance(part, str)]
    # A place stands between words, so a name or a number never continues across it.
    plain = " {} ".join(outside)
    problems = set(_place_problems(parts, frozenset(places)))

    if not text:
        problems.add(TextProblem.EMPTY)

    if any(_has_number(part) for part in outside):
        problems.add(TextProblem.NUMBER)

    if _has_date(plain):
        problems.add(TextProblem.DATE)

    if any(_has_name(part, known_names) for part in outside):
        problems.add(TextProblem.NAME)

    # With a letter in each place, so that "{model}'s" doesn't look like an opening quote.
    if _has_quotation(_PLACE.sub("x", text)):
        problems.add(TextProblem.QUOTATION)

    if any(_is_odd(character) for part in outside for character in part):
        problems.add(TextProblem.ODD_CHARACTER)

    if not _is_english(plain):
        problems.add(TextProblem.NOT_ENGLISH)

    return CheckedText(() if problems else parts, frozenset(problems))


def has_only_known_numbers(tag: str, model_texts: Iterable[str]) -> bool:
    """Whether every number in a tag of AI, in digits or words, also stands on the model."""
    known = [number for text in model_texts for number in _numbers(text)]

    return all(
        any(_is_same_number(number, known_number) for known_number in known)
        for number in _numbers(tag)
    )


def _is_same_number(number: _Number, known: _Number) -> bool:
    """ "25 kilo" isn't "25 mm", but "7 slots" may be the 7 of "comb 7"."""
    if number.value is None or number.value != known.value:
        return False

    if number.unit is None and known.unit is None:
        return True

    return number.unit == known.unit or (number.unit is None and number.behind is None)


def _parts(text: str) -> Iterator[str | Place]:
    end = 0

    for match in _PLACE.finditer(text):
        if match.start() > end:
            yield text[end : match.start()]

        yield Place(match[1])
        end = match.end()

    if end < len(text):
        yield text[end:]


def _place_problems(parts: Sequence[str | Place], places: frozenset[str]) -> Iterator[TextProblem]:
    for position, part in enumerate(parts):
        if isinstance(part, str):
            if "{" in part or "}" in part:
                yield TextProblem.BROKEN_PLACE

            continue

        if part.name not in places:
            yield TextProblem.UNKNOWN_PLACE

        before = parts[position - 1] if position else ""
        after = parts[position + 1] if position + 1 < len(parts) else ""

        if (
            isinstance(before, Place)
            or isinstance(after, Place)
            or not _BEFORE_PLACE.search(before)
            or not _AFTER_PLACE.search(after)
        ):
            yield TextProblem.BROKEN_PLACE


def _plain_letters(text: str) -> str:
    """Lower case without accents, wide letters or other hyphens, to compare words."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    plain = "".join(character for character in decomposed if not unicodedata.combining(character))

    return plain.replace("\u2010", "-").replace("\u2011", "-").replace("’", "'")


def _has_number(text: str) -> bool:
    """D8, "What counts as a number"."""
    # Digits of every script, and signs such as ½, ² and Ⅳ.
    if any(character.isnumeric() for character in text):
        return True

    if _NUMBERED_THING.search(text):
        return True

    return any(_is_number_word(word) for word in _HYPHENATED.findall(_plain_letters(text)))


def _is_number_word(word: str) -> bool:
    """ "Twenty-five" is a number, "two-part" is a word with a number inside it."""
    pieces = word.split("-")

    if all(piece == "one" for piece in pieces):
        return False

    return all(_NUMBERS_GLUED.fullmatch(piece) or _ROMAN.fullmatch(piece) for piece in pieces)


def _has_date(text: str) -> bool:
    for sentence in _SENTENCE_END.split(text):
        words = _WORD.findall(sentence)

        if any(_plain_letters(word) in _DATE_WORDS for word in words):
            return True

        if any(word in _CAPITAL_DATE_WORDS for word in words[1:]):
            return True

    return False


def _name_words(text: str) -> list[str]:
    return re.findall(r"[^\W_]+", _plain_letters(text))


def _has_name(text: str, known_names: Iterable[str]) -> bool:
    """Whether a whole name stands in the text, whatever its capitals and punctuation."""
    words = f" {' '.join(_name_words(text))} "

    return any(
        f" {name} " in words
        for name in (" ".join(_name_words(known)) for known in known_names)
        if name
    )


def _has_quotation(text: str) -> bool:
    return bool(_DOUBLE_QUOTES.intersection(text) or _SINGLE_QUOTE_OPENS.search(text))


def _is_odd(character: str) -> bool:
    """Anything but letters and ordinary punctuation, such as invisible characters or markup."""
    is_handled_elsewhere = character.isnumeric() or character in _DOUBLE_QUOTES or character in "{}"

    return not (
        character.isalpha()
        or character in " \n"
        or character in _PUNCTUATION
        or is_handled_elsewhere
    )


def _is_english(text: str) -> bool:
    if any(character.isalpha() and not _is_latin(character) for character in text):
        return False

    word_count = 0
    has_english = False

    for sentence in _SENTENCE_END.split(text):
        words = [word.casefold().replace("’", "'") for word in _WORD.findall(sentence)]
        english = sum(word in _ENGLISH for word in words)
        other = sum(word in _OTHER_LANGUAGES and word not in _ENGLISH for word in words)
        word_count += len(words)
        has_english = has_english or english > 0

        if other and other >= english:
            return False

        if len(words) >= _MIN_WORDS_TO_JUDGE and english < _MIN_ENGLISH_SHARE * len(words):
            return False

    # A few words without any sign of a language, such as "Compatible brackets", can't be judged.
    return has_english or word_count < _MIN_WORDS_TO_JUDGE


def _is_latin(character: str) -> bool:
    return unicodedata.name(character, "").startswith("LATIN")


@dataclass(frozen=True)
class _Number:
    """A number in a name or a tag."""

    value: Decimal | str | None  # None: it can be read in two ways, so it equals nothing
    unit: str | None
    behind: str | None  # the word or sign behind it when that is no known unit


def _numbers(text: str) -> Iterator[_Number]:
    plain = _HYPHEN_BEFORE_UNIT.sub(" ", _plain_letters(_spelled_out_signs(text)))

    for match in _NUMBER_IN_NAME.finditer(plain):
        digits, sign, word = match["digits"], match["sign"], match["word"]
        value: Decimal | str | None

        if digits:
            is_ambiguous = _AMBIGUOUS_DIGITS.fullmatch(digits)
            value = None if is_ambiguous else Decimal(digits.replace(",", "."))
        elif sign:
            value = sign
        elif _is_number_word(word):
            value = _value_of(word)
        else:
            continue

        yield _Number(value, match["unit"], match["behind"])


def _spelled_out_signs(text: str) -> str:
    """Keeps ½ and Ⅳ in one piece: taken apart they would be other numbers."""
    return "".join(
        f" <{unicodedata.numeric(character)}> "
        if character.isnumeric() and not character.isdecimal()
        else character
        for character in text
    )


def _value_of(word: str) -> Decimal | str:
    """ "Two" is the same number as 2, and "twenty-five" as 25."""
    values = [_CARDINALS.get(piece) for piece in word.split("-")]

    match values:
        case [int(value)]:
            return Decimal(value)
        case [int(tens), int(units)] if tens >= 20 and 0 < units < 10:
            return Decimal(tens + units)
        case _:
            return word

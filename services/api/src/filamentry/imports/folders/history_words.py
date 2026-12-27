"""The sentences about watched folders in the history, as in ``docs/design/D9.md``."""

from filamentry.activity.contracts import NamePart
from filamentry.activity.sentences import counted
from filamentry.imports.history_text import Words

_COPIES_STAY = "Files that were copied stay."


def added(name: str) -> Words:
    return Words(sentence=t"Added the folder {NamePart(name)}")


def changed(name: str) -> Words:
    return Words(sentence=t"Changed the folder {NamePart(name)}")


def paused(name: str) -> Words:
    return Words(sentence=t"Paused the folder {NamePart(name)}")


def resumed(name: str) -> Words:
    return Words(sentence=t"Started watching {NamePart(name)} again")


def removed(name: str) -> Words:
    return Words(sentence=t"Removed the folder {NamePart(name)}", detail=_COPIES_STAY)


def is_empty(name: str) -> Words:
    return Words(
        sentence=t"Confirmed that the folder {NamePart(name)} is empty", detail=_COPIES_STAY
    )


def brought_back(file_name: str) -> Words:
    return Words(sentence=t"Brought back {NamePart(file_name)}")


def left_out(number: int, folder: str) -> Words:
    """In one step at the end of the first look."""
    return Words(sentence=t"Left out {counted(number, 'file')} of {NamePart(folder)}")

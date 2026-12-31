"""The sentences about collections, tags and saved searches themselves; see ``history_text.py``."""

from filamentry.activity.contracts import LinkedItem, NamePart
from filamentry.activity.sentences import counted
from filamentry.library.history_text import Words, full_stop


def named_added(thing: LinkedItem) -> Words:
    """``thing`` is a collection or a tag."""
    return Words(sentence=t"Added the {thing.kind} {thing}")


def named_renamed(thing: LinkedItem, old_name: str) -> Words:
    new_name = thing.name or ""

    return Words(
        sentence=t"Renamed the {thing.kind} {thing}",
        detail=t"{old_name} to {new_name}{full_stop(new_name)}",
    )


def named_merged(thing: LinkedItem, into: LinkedItem, models: int) -> Words:
    return Words(
        sentence=t"Merged {thing} into {into}", detail=f"{counted(models, 'model')} changed."
    )


def named_deleted(thing: LinkedItem, models: int) -> Words:
    stay = "stays" if models == 1 else "stay"

    return Words(
        sentence=t"Deleted the {thing.kind} {thing}",
        detail=f"{counted(models, 'model')} {stay}." if models else None,
    )


def search_saved(name: str) -> Words:
    return Words(sentence=t"Saved the search {NamePart(name)}")


def search_changed(name: str) -> Words:
    return Words(sentence=t"Changed the search {NamePart(name)}")


def search_renamed(old_name: str, name: str) -> Words:
    return Words(
        sentence=t"Renamed the search {NamePart(name)}",
        detail=t"{old_name} to {name}{full_stop(name)}",
    )


def search_deleted(name: str) -> Words:
    return Words(sentence=t"Deleted the search {NamePart(name)}")

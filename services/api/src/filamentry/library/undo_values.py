"""Names of the library's values that an undo depends on (``UndoRule.depends_on``).

Every entry that changes a value lists its name, so that the history knows which undo came too late.
Another module that writes the entry about such a change uses the names in ``service.py``.
"""

from uuid import UUID

from filamentry.library.text import fold


def model_value(model_id: UUID, field: str) -> str:
    return f"model.{field}:{model_id}"


def parts_joined(model_id: UUID) -> str:
    """Ends when a part joins the model: from then on its first part can't lose its name again."""
    return model_value(model_id, "parts_joined")


def tag_value(model_id: UUID, tag: str) -> str:
    return f"model.tag:{model_id}:{fold(tag)}"


def collection_value(model_id: UUID, collection_id: UUID) -> str:
    return f"model.collection:{model_id}:{collection_id}"


def collection_itself(collection_id: UUID) -> str:
    """Its name, and whether it is there."""
    return f"collection.itself:{collection_id}"


def collection_unused(collection_id: UUID) -> str:
    """An added collection can be taken back until a model is in it."""
    return f"collection.unused:{collection_id}"


def tag_itself(tag_id: UUID) -> str:
    return f"tag.itself:{tag_id}"


def tag_unused(tag: str) -> str:
    return f"tag.unused:{fold(tag)}"


def saved_search_value(search_id: UUID) -> str:
    return f"saved_search:{search_id}"


def is_there(row_id: UUID) -> str:
    """Of a tag or collection that others were merged into: renaming it stands in nobody's way."""
    return f"library.is_there:{row_id}"


def link_value(link_id: UUID) -> str:
    return f"model.link:{link_id}"


def part_value(part_id: UUID, field: str) -> str:
    return f"part.{field}:{part_id}"


def part_revisions(part_id: UUID) -> str:
    """Which revisions a part has: added, merged into it or split off."""
    return part_value(part_id, "revisions")


def revision_value(revision_id: UUID, field: str) -> str:
    return f"revision.{field}:{revision_id}"


def revision_unused(revision_id: UUID) -> str:
    """An added revision can be taken back until a print, a fit result or a plan uses it."""
    return revision_value(revision_id, "unused")


def fit_record_value(fit_record_id: UUID) -> str:
    """One verdict, apart from the fit of its revision: an older verdict does not change that."""
    return f"fit_record:{fit_record_id}"


def description_value(model_id: UUID) -> str:
    return model_value(model_id, "description")


def related_value(first_id: UUID, second_id: UUID) -> str:
    """The answer about two models, with the smaller ID first."""
    return f"models.related:{first_id}:{second_id}"


def file_value(model_file_id: UUID, field: str) -> str:
    return f"file.{field}:{model_file_id}"

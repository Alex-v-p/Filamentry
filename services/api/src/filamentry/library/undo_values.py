"""Names of the library's values that an undo depends on (``UndoRule.depends_on``).

Every entry that changes a value lists its name, so that the history knows which undo came too late.
Another module that writes the entry about such a change uses the names in ``service.py``.
"""

from uuid import UUID

from filamentry.library.text import fold


def model_value(model_id: UUID, field: str) -> str:
    return f"model.{field}:{model_id}"


def tag_value(model_id: UUID, tag: str) -> str:
    return f"model.tag:{model_id}:{fold(tag)}"


def collection_value(model_id: UUID, collection_id: UUID) -> str:
    return f"model.collection:{model_id}:{collection_id}"


def link_value(link_id: UUID) -> str:
    return f"model.link:{link_id}"


def part_value(part_id: UUID, field: str) -> str:
    return f"part.{field}:{part_id}"


def revision_value(revision_id: UUID, field: str) -> str:
    return f"revision.{field}:{revision_id}"


def revision_unused(revision_id: UUID) -> str:
    """An added revision can be taken back until a print, a fit result or a plan uses it."""
    return revision_value(revision_id, "unused")


def description_value(model_id: UUID) -> str:
    return model_value(model_id, "description")

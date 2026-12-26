"""Names of this module's values that an undo depends on (``UndoRule.depends_on``).

Every entry that changes a value lists its name, so that the history knows which undo came too late.
Another module that writes the entry about such a change uses the names in ``service.py``.
"""

from uuid import UUID


def plate_contents(plate_id: UUID) -> str:
    return f"plate.contents:{plate_id}"


def plate_slice(plate_id: UUID) -> str:
    """The file of a slicer that the plate goes by."""
    return f"plate.slice:{plate_id}"


def plate_estimate(plate_id: UUID) -> str:
    """Which figures count for the plate."""
    return f"plate.estimate:{plate_id}"


def plate_setting(plate_id: UUID, field: str) -> str:
    """The colour, material, printer or nozzle that the owner set on the plate."""
    return f"plate.{field}:{plate_id}"


def plate_unused(plate_id: UUID) -> str:
    """A plate added by hand can be taken back until a file, a plan or a print uses it."""
    return f"plate.unused:{plate_id}"


def object_link(object_id: UUID) -> str:
    """Which part an object of a file is a copy of."""
    return f"object.part:{object_id}"


def same_file(record_id: UUID) -> str:
    """The owner's choice about a file that the app already had."""
    return f"import.same_file:{record_id}"


def file_place(model_file_id: UUID) -> str:
    """Where in the watched folder a file of the library is, and whether it is looked for."""
    return f"file.place:{model_file_id}"


def file_revision(model_file_id: UUID) -> str:
    """Which revision a file of the library is with, or that it was deleted."""
    return f"file.revision:{model_file_id}"


def folder_models(acceptance_id: str) -> str:
    """The models that were added when files of a watched folder were accepted in one step."""
    return f"folder.models:{acceptance_id}"

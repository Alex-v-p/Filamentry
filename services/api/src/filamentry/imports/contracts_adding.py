"""The words of adding a file: what can be asked, answered and shown. Codes only; the web app makes
the sentences. The rules are in ``docs/design/D3.md``."""

from enum import StrEnum


class ShownStatus(StrEnum):
    """ "Behaviour: status of an import"."""

    WAITING = "waiting"
    CHECKING = "checking"
    READY = "ready"
    QUESTION = "question"
    NOT_READ = "not_read"  # kept without its shape
    ADDED = "added"
    TURNED_DOWN = "turned_down"
    DISCARDED = "discarded"


class StatusFilter(StrEnum):
    CHECKING = "checking"
    NEEDS_YOU = "needs_you"
    ADDED = "added"
    TURNED_DOWN = "turned_down"


class Device(StrEnum):
    COMPUTER = "computer"
    PHONE = "phone"


class QuestionCode(StrEnum):
    """One per question page of D3. The first eight say where the file belongs."""

    SAME_FILE = "same_file"  # B10
    SAME_PROJECT = "same_project"  # B33, and B84 when only its sliced file is new
    SAME_SHAPE = "same_shape"  # B98
    CLOSE_SHAPE = "close_shape"  # B11
    SHAPE_FOR_MODEL = "shape_for_model"  # B102
    WHICH_PLATE = "which_plate"  # B9, B76
    SAVED_LINK = "saved_link"  # B12
    WHICH_MODEL = "which_model"  # B88

    PLATE_PER_FILE = "plate_per_file"  # B96
    WHICH_PART = "which_part"  # B86, B32.21: one row per shape
    NEW_PLATE_CONTENTS = "new_plate_contents"  # B32.33
    WHICH_PROJECT = "which_project"  # B104
    SHAPE_SLICED = "shape_sliced"  # "Is this the shape you sliced?"
    KEEP_OR_NEW_FIGURES = "keep_or_new_figures"  # B32.2, B32.36, B32.48
    TICK_SLICED_AS_NOW = "tick_sliced_as_now"  # "I sliced the plate as it is now"


class Belongs(StrEnum):
    """Where a file goes. It answers the questions about that, and it is "Add as" too."""

    NEW_MODEL = "new_model"  # also "a separate entry"
    WHOLE_MODEL = "whole_model"  # a file of the model, not of one revision
    PROJECT = "project"  # the same project again, or a sliced file for it
    OLDER_FILE = "older_file"  # kept with the model, and nothing on its plates changes
    REVISION = "revision"  # the shape of this revision, or "sliced again"
    NEW_REVISION = "new_revision"
    FIRST_SHAPE = "first_shape"  # the shape of a model that had none
    PLATE = "plate"
    NEW_PLATE = "new_plate"


class ShapeRole(StrEnum):
    """What one shape of the file is, for a model with several parts."""

    PART = "part"
    NEW_PART = "new_part"
    LEAVE_OUT = "leave_out"


class FileRoleHere(StrEnum):
    """What one sliced file of a drop is for."""

    PLATE = "plate"
    NEW_PLATE = "new_plate"
    LEAVE_OUT = "leave_out"


class ProjectChoice(StrEnum):
    NEW = "new"
    HERE = "here"
    LATER = "later"  # the question stays open on the model


class ShapeMatch(StrEnum):
    SAME = "same"
    CLOSE = "close"
    MIRRORED = "mirrored"
    DIFFERENT = "different"
    NOT_COMPARED = "not_compared"  # too slow, too big or not there: never the same


class PlatePlace(StrEnum):
    """What happens to the figures that a file brings to a plate."""

    IN_USE = "in_use"
    BESIDE = "beside"
    NEW_PLATE = "new_plate"
    KEPT = "kept"  # the plate keeps what it has


class WaitingFor(StrEnum):
    """Why the main button can't add yet."""

    READING = "reading"
    ANSWER = "answer"
    PARTS = "parts"  # two or more parts: the parts step comes first
    PLATE = "plate"
    PLATE_CONTENTS = "plate_contents"
    NOTHING_TO_ADD = "nothing_to_add"


class DraftPurpose(StrEnum):
    FILES = "files"
    REVISION = "revision"
    SHAPE = "shape"
    ATTACH = "attach"

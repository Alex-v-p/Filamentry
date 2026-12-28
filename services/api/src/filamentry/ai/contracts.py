"""What other modules may know about the AI features."""

from enum import StrEnum


class ProviderKind(StrEnum):
    OFF = "off"
    FAKE = "fake"  # canned sample output, never presented as real
    OPENAI_COMPATIBLE = "openai_compatible"


class Feature(StrEnum):
    ASK = "ask"
    TAGS = "tags"
    SUMMARIES = "summaries"
    DETECTION = "detection"
    MEANING = "meaning"


class AiState(StrEnum):
    """Asleep or unreachable is a different fact from switched off."""

    READY = "ready"
    UNKNOWN = "unknown"  # not checked yet
    UNREACHABLE = "unreachable"
    REFUSED = "refused"  # the configured address or model is not allowed
    NOT_CONFIGURED = "not_configured"
    SWITCHED_OFF = "switched_off"


class RunStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    TIMED_OUT = "timed_out"
    CANCELLED = "cancelled"


class ProposalKind(StrEnum):
    TAG = "tag"
    SUMMARY = "summary"
    DESCRIPTION = "description"
    SEARCH_FILTER = "search_filter"


class ProposalStatus(StrEnum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    UNDONE = "undone"
    SUPERSEDED = "superseded"


class DetectionKind(StrEnum):
    LOOSE_STRANDS = "loose_strands"
    LIFTED_CORNER = "lifted_corner"
    PART_MOVED = "part_moved"


class Sensitivity(StrEnum):
    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"


class SampleStatus(StrEnum):
    PENDING = "pending"
    CHECKED = "checked"
    MISSED = "missed"
    # Neither checked nor missed: after the last printer status, when nobody saw the print end.
    NOT_COUNTED = "not_counted"


class MissReason(StrEnum):
    """Why a look wasn't checked, in the order of D7."""

    NO_FRAME = "no_frame"
    STALE_FRAME = "stale_frame"
    FROZEN_FRAME = "frozen_frame"
    UNSUPPORTED_PICTURE = "unsupported_picture"
    MODEL_UNAVAILABLE = "model_unavailable"
    MODEL_TIMEOUT = "model_timeout"
    INVALID_REPLY = "invalid_reply"
    NOT_RUN = "not_run"  # the detector did not run at all, for example the worker was down
    SKIPPED = "skipped"  # a newer frame replaced it before it was checked
    NOT_ON_YET = "not_on_yet"
    DETECTION_OFF = "detection_off"
    AI_OFF = "ai_off"
    NO_PICTURE_MODEL = "no_picture_model"
    WATCHING_PAUSED = "watching_paused"
    BEFORE_FIRST_STATUS = "before_first_status"
    SAMPLE_AI_ONLY = "sample_ai_only"


# ── Runs over several models ────────────────────────────────────────────────────────────────────
class RunItemState(StrEnum):
    WAITING = "waiting"
    DONE = "done"
    NOT_DONE = "not_done"


class RunStarter(StrEnum):
    OWNER = "owner"
    IMPORT = "import"
    APP = "app"  # keeping search by meaning up to date


# ── Camera detection ────────────────────────────────────────────────────────────────────────────
class DetectionSource(StrEnum):
    DEMO = "demo"  # the recording
    OWN = "own"


class SavedPrintState(StrEnum):
    WAITING = "waiting"  # for the next print
    SAVING = "saving"
    ENDED = "ended"
    STOPPED = "stopped"
    LIMIT = "limit"
    DISK_FULL = "disk_full"


class TrialKind(StrEnum):
    OWN = "own"
    SAMPLE = "sample"


class TrialLabel(StrEnum):
    LOOSE_STRANDS = "loose_strands"
    LIFTED_CORNER = "lifted_corner"
    PART_MOVED = "part_moved"
    NOTHING_WRONG = "nothing_wrong"


class TrialRunState(StrEnum):
    RUNNING = "running"
    STOPPED = "stopped"
    FINISHED = "finished"
    CANCELLED = "cancelled"


# ── Suggested tags ──────────────────────────────────────────────────────────────────────────────
class SuggestionMaker(StrEnum):
    RULE = "rule"
    AI = "ai"


class SuggestionState(StrEnum):
    OPEN = "open"
    ACCEPTED = "accepted"
    CHANGED = "changed"  # the owner saved his own word instead
    REJECTED = "rejected"
    REPLACED = "replaced"  # by a newer run
    DROPPED = "dropped"  # not remembered: the tag may be suggested again


# ── Changes to the library that AI proposes ─────────────────────────────────────────────────────
class ChangeSort(StrEnum):
    NEW_COLLECTION = "new_collection"
    COLLECTION_MODELS = "collection_models"
    TAG_MODELS = "tag_models"


class ChangeState(StrEnum):
    OPEN = "open"
    SAVING = "saving"  # nothing may end it now
    ACCEPTED = "accepted"
    TURNED_DOWN = "turned_down"
    ENDED = "ended"
    UNDONE = "undone"


# ── Search by meaning ───────────────────────────────────────────────────────────────────────────
class MeaningField(StrEnum):
    NAME = "name"
    OTHER_NAME = "other_name"
    TAG = "tag"
    NOTE = "note"
    PART_NAME = "part_name"

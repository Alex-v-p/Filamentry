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
    NO_FRAME = "no_frame"
    STALE_FRAME = "stale_frame"
    FROZEN_FRAME = "frozen_frame"
    UNSUPPORTED_PICTURE = "unsupported_picture"
    MODEL_UNAVAILABLE = "model_unavailable"
    MODEL_TIMEOUT = "model_timeout"
    INVALID_REPLY = "invalid_reply"
    SKIPPED = "skipped"  # a newer frame replaced it before it was checked
    NOT_RUN = "not_run"  # the detector did not run at all, for example the worker was down

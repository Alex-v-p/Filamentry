"""Which topic an entry falls under. Worked out on reading, so it can still change later."""

from collections.abc import Mapping

from sqlalchemy import ColumnElement, case

from filamentry.activity.contracts import ActivityTopic
from filamentry.activity.models import ActivityRecord

# What the action is about, where the target says something else: a slot belongs to a printer, a
# reservation to a spool and a found problem to a print. These count before the kinds below.
_BY_ACTION: Mapping[str, ActivityTopic] = {
    "slot.": ActivityTopic.FILAMENT,
    "reservation.": ActivityTopic.PLANS,
    "detection.": ActivityTopic.ALERTS,
}

_BY_TARGET_TYPE: Mapping[ActivityTopic, frozenset[str]] = {
    ActivityTopic.MODELS: frozenset(
        {
            "library",
            "model",
            "part",
            "revision",
            "source",
            "tag",
            "collection",
            "file",
            "import",
            "plate",
            "estimate",
            "ai_proposal",
            "ai_run",
        }
    ),
    ActivityTopic.FILAMENT: frozenset({"spool", "slot"}),
    ActivityTopic.PLANS: frozenset(
        {"plan", "print_project", "planned_run", "schedule", "reservation"}
    ),
    ActivityTopic.PRINTS: frozenset({"attempt", "print"}),
    ActivityTopic.ALERTS: frozenset({"alert", "incident", "ai_trial"}),
}

# What nothing above claims, so a new kind is never unfindable.
_OTHERWISE = ActivityTopic.SETTINGS


def topic_of(action: str, target_type: str) -> ActivityTopic:
    for prefix, topic in _BY_ACTION.items():
        if action.startswith(prefix):
            return topic

    for topic, kinds in _BY_TARGET_TYPE.items():
        if target_type in kinds:
            return topic

    return _OTHERWISE


def topic_column() -> ColumnElement[str]:
    """The same rule as ``topic_of``, for use in a query."""
    by_action = [
        (ActivityRecord.action.startswith(prefix, autoescape=True), topic.value)
        for prefix, topic in _BY_ACTION.items()
    ]
    by_target_type = [
        (ActivityRecord.target_type.in_(kinds), topic.value)
        for topic, kinds in _BY_TARGET_TYPE.items()
    ]

    return case(*by_action, *by_target_type, else_=_OTHERWISE.value)

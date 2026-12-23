"""Every action the code records, and which of them still have no typed sentence.

The actions are read from the source, so a new one can't be forgotten: it needs a sentence, with a
row in docs/design/D9.md, "What is written down".
"""

import ast

import pytest

from tests.test_activity_sentences_source import (
    SOURCE,
    ActionReader,
    Recorded,
    SentenceForm,
    SourceFile,
    source_files,
)

# Recorded with only a summary. THIS LIST ONLY GETS SHORTER: a module that gives an action its
# sentence takes it out here, and nothing is ever added.
WITHOUT_SENTENCE: dict[str, set[str]] = {
    "ai": {
        "ai.controls_changed",
        "ai.proposal_accepted",
        "ai.proposal_proposed",
        "ai.proposal_rejected",
        "ai.proposal_undone",
        "ai.run_cancelled",
        "ai.run_finished",
        "ai.run_retried",
        "detection.finding_raised",
        "detection.trial_created",
        "detection.trial_deleted",
        "detection.trial_finished",
        "detection.trial_started",
    },
    "alerts": {
        "alert.answered",
        "alert.closed",
        "alert.marked_new",
        "alert.opened",
        "alert.reopened",
        "alert.resolved",
        "alert.seen",
        "alert_kind.muted",
        "alert_kind.unmuted",
        "alerts.all_seen",
    },
    "auth": {
        "auth.failed",
        "auth.password_reset",
        "auth.password_set",
        "auth.signed_in",
        "auth.signed_out",
    },
    "imports": {
        "estimate.accepted",
        "estimate.set",
        "file.duplicate_linked",
        "file.imported",
        "folder.accepted",
        "folder.available",
        "folder.trusted",
        "folder.unavailable",
        "import.cancelled",
        "import.confirmed",
        "import.failed",
        "import.retried",
        "parts.linked",
        "plate.added",
        "plate.contents_changed",
        "scan.completed",
    },
    "library": {
        "file.attached",
        "file.missing",
        "file.returned",
        "model.added",
        "model.archived",
        "model.favourited",
        "model.restored",
        "model.unfavourited",
        "model.updated",
        "models.collected",
        "models.tagged",
        "part.added",
        "part.merged",
        "part.reordered",
        "part.split",
        "part.updated",
        "print.recorded",
        "revision.added",
        "revision.fit_recorded",
        "revision.preferred",
        "revision.unpreferred",
        "revision.updated",
        "source.updated",
        "tag.accepted",
        "tag.added",
        "tag.locked",
        "tag.rejected",
        "tag.removed",
        "tag.suggested",
        "tag.unlocked",
    },
    "printer": {
        "attempt.contents_changed",
        "attempt.logged",
        "attempt.matched",
        "attempt.merged",
        "attempt.observed",
        "attempt.photo_added",
        "attempt.state_changed",
        "attempt.unmatched",
        "attempt.updated",
        "printer.monitoring_paused",
        "printer.monitoring_resumed",
    },
    "spools": {
        "ledger.adjusted",
        "ledger.consumed",
        "ledger.corrected",
        "ledger.simulated",
        "reservation.awaiting_usage",
        "reservation.closed",
        "reservation.created",
        "reservation.released",
        "reservation.restored",
        "slot.assigned",
        "slot.cleared",
        "spool.added",
        "spool.amount_estimated",
        "spool.restored",
        "spool.retired",
        "spool.tare_corrected",
        "spool.updated",
        "spool.weighed",
        "spool_settings.updated",
    },
}

# Their row in D9 has nothing to link or mark, so their sentence may be plain text. Keep this short:
# for every other action plain text means that its links were forgotten.
PLAIN_TEXT_BY_DESIGN = {
    "auth.failed",
    "auth.password_reset",
    "auth.password_set",
    "auth.signed_in",
    "auth.signed_out",
}


def _is_finished(entry: Recorded) -> bool:
    if entry.sentence is SentenceForm.PLAIN:
        return entry.action in PLAIN_TEXT_BY_DESIGN

    return entry.sentence is SentenceForm.TYPED


def test_every_recorded_action_has_a_sentence_or_is_still_waiting_for_one() -> None:
    recorded = list(ActionReader(source_files()).recorded())
    waiting: dict[str, set[str]] = {}

    # One place without a sentence is enough: that action isn't finished yet.
    for entry in recorded:
        if not _is_finished(entry):
            waiting.setdefault(entry.module, set()).add(entry.action)

    assert recorded
    assert waiting == WITHOUT_SENTENCE
    assert {entry.action for entry in recorded} >= PLAIN_TEXT_BY_DESIGN


# A module of ours, with the call of its helper left open.
_MODULE = """
from filamentry.activity.contracts import ActivityEvent
from filamentry.activity.sentences import counted, old_to_new
from filamentry.activity.service import undo_text

def note(action, summary=None, *, sentence=None):
    ActivityEvent(OWNER, action, "spool", None, summary=summary, sentence=sentence)

def moved(spool):
    return t"Moved {{spool}}"

def renamed(spool):
    return f"Renamed {{spool}}"

def save(spool, session):
    text = t"Weighed {{spool}}"
    undone = undo_text(session, spool)
    note("spool.other", sentence=t"Added {{spool}}")
    note("spool.tried", {arguments})
"""

_TRIED = {"spool.other", "spool.tried"}


@pytest.mark.parametrize(
    ("arguments", "form"),
    [
        ('"Weighed it"', SentenceForm.MISSING),
        ('sentence="Weighed it"', SentenceForm.PLAIN),
        ('sentence=f"Weighed {spool}"', SentenceForm.PLAIN),
        ('sentence=t"Weighed it"', SentenceForm.PLAIN),
        ('sentence="Weighed " + spool', SentenceForm.PLAIN),
        ('sentence=counted(2, "spool")', SentenceForm.PLAIN),
        ("sentence=renamed(spool)", SentenceForm.PLAIN),
        ('sentence=text if spool else "Weighed it"', SentenceForm.PLAIN),
        ("sentence=text", SentenceForm.TYPED),
        ("sentence=moved(spool)", SentenceForm.TYPED),
        ("sentence=old_to_new(None, spool)", SentenceForm.TYPED),
        ("sentence=undone.sentence", SentenceForm.TYPED),
    ],
)
def test_plain_text_is_told_from_a_typed_sentence(arguments: str, form: SentenceForm) -> None:
    tried = SourceFile(
        SOURCE / "spools" / "tried.py", ast.parse(_MODULE.format(arguments=arguments))
    )
    recorded = ActionReader([*source_files(), tried]).recorded()

    # Each caller of the helper counts by itself.
    assert {entry.action: entry.sentence for entry in recorded if entry.action in _TRIED} == {
        "spool.other": SentenceForm.TYPED,
        "spool.tried": form,
    }


def test_a_sentence_that_cannot_be_followed_fails() -> None:
    tried = SourceFile(
        SOURCE / "spools" / "tried.py", ast.parse(_MODULE.format(arguments="sentence=WORDS[spool]"))
    )

    with pytest.raises(AssertionError, match="tried"):
        list(ActionReader([tried]).recorded())

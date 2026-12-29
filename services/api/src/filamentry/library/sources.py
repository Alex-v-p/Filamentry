"""Saved web addresses of models. They are stored and shown, never fetched."""

import re
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any
from urllib.parse import unquote, urlsplit
from uuid import UUID

from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.activity.sentences import change
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, NotFoundError
from filamentry.library import history_page_text, history_text
from filamentry.library.history_text import FieldChange, Words
from filamentry.library.indexing import reindex
from filamentry.library.models import Alias, Model, ModelFile, SourceLink
from filamentry.library.records import get_model, log, model_item
from filamentry.library.text import check_url, fold, text_or_none, url_key
from filamentry.library.text import words as words_of
from filamentry.library.undo_rows import Rows, rows_of
from filamentry.library.undo_values import link_value


@dataclass(frozen=True)
class ModelMatch:
    model_id: UUID
    model_name: str
    url: str


def saved_elsewhere(session: Session, url: str) -> list[ModelMatch]:
    """Models that already have this address, however it is written."""
    rows = session.execute(
        select(Model.id, Model.name, SourceLink.url)
        .join(SourceLink, SourceLink.model_id == Model.id)
        .where(SourceLink.url_key == url_key(url))
        .order_by(Model.name)
    ).all()

    return [ModelMatch(model_id, name, saved) for model_id, name, saved in rows]


def title_from_source(url: str) -> str:
    """An editable default from an already validated address."""
    parts = urlsplit(url)
    slug = unquote(parts.path.rstrip("/").rsplit("/", 1)[-1])
    words = re.sub(r"[-_+]+", " ", re.sub(r"\.[a-zA-Z0-9]{2,4}$", "", slug))
    label = " ".join("".join(ch for ch in words if ch.isprintable()).split())

    return label[:1].upper() + label[1:120] if label else (parts.hostname or url)[:120]


def saved_source_for_create(session: Session, url: str, *, reuse: bool) -> ModelMatch | None:
    """Two quick saves of the same address see the same entry."""
    key = url_key(url)
    session.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(f"link:{key}", 0))))

    if not reuse:
        return None

    row = session.execute(
        select(Model.id, Model.name, SourceLink.url)
        .join(SourceLink, SourceLink.model_id == Model.id)
        .where(
            SourceLink.url_key == key,
            Model.archived_at.is_(None),
        )
        .order_by(Model.id)
        .with_for_update(of=Model)
        .limit(1)
    ).first()

    return ModelMatch(*row) if row is not None else None


def _file_name_words(name: str) -> set[str]:
    # Version and plate markers say nothing about which model a file belongs to.
    return {word for word in words_of(PurePosixPath(name).stem) if len(word) > 2}


def link_only_matches(session: Session, file_name: str) -> list[ModelMatch]:
    """Saved links without files that an uploaded file probably belongs to, best first."""
    wanted = _file_name_words(file_name)
    has_file = exists().where(ModelFile.model_id == Model.id)
    rows = session.execute(
        select(Model.id, Model.name, SourceLink.url)
        .join(SourceLink, SourceLink.model_id == Model.id)
        .where(~has_file, Model.archived_at.is_(None))
    ).all()
    scored: dict[UUID, tuple[float, ModelMatch]] = {}

    for model_id, name, url in rows:
        aliases = session.scalars(select(Alias.label).where(Alias.model_id == model_id))
        last_segment = unquote(urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1])
        score = 0.0

        for candidate in (name, last_segment, *aliases):
            known = _file_name_words(candidate)

            if known and wanted:
                score = max(score, len(wanted & known) / len(wanted | known))

        if score >= 0.3 and score > scored.get(model_id, (0.0, None))[0]:
            scored[model_id] = (score, ModelMatch(model_id, name, url))

    ranked = sorted(scored.values(), key=lambda item: (-item[0], fold(item[1].model_name)))

    return [match for _, match in ranked]


def _lock_link(session: Session, link_id: UUID) -> tuple[Model, SourceLink] | None:
    """Locks the link's model and reads the link again, as the lock holder before us left it.

    None when the link is gone, also when it was removed while we waited.
    """
    link = session.get(SourceLink, link_id)

    if link is None:
        return None

    model = get_model(session, link.model_id, lock=True)
    link = session.get(SourceLink, link_id, populate_existing=True)

    return None if link is None else (model, link)


def _log_source(
    session: Session,
    actor: Actor,
    model: Model,
    link_id: UUID,
    words: Words,
    changes: dict[str, Any],
    before: Rows,
) -> UUID:
    item = model_item(model)
    event_id = log(
        session,
        actor,
        "source.updated",
        item,
        words.sentence,
        words.detail,
        models=[item],
        before=before,
        changes=changes,
        facts={"link_id": str(link_id)},
        changed_values=[link_value(link_id)],
    )
    reindex(session, model.id)

    return event_id


def find_source(session: Session, model_id: UUID, url: str) -> UUID | None:
    """The link of this model that has the address already, however it is written."""
    return session.scalar(
        select(SourceLink.id).where(
            SourceLink.model_id == model_id, SourceLink.url_key == url_key(url)
        )
    )


def save_link(
    session: Session,
    model_id: UUID,
    url: str,
    label: str | None,
    version_text: str | None = None,
) -> SourceLink:
    """Stores a link without writing history, for a caller that writes one entry for more."""
    link = SourceLink(
        model_id=model_id,
        url=check_url(url),
        url_key=url_key(url),
        label=label,
        version_text=version_text,
    )
    session.add(link)
    session.flush()

    return link


def add_source(
    session: Session,
    actor: Actor,
    model_id: UUID,
    url: str,
    label: str | None = None,
    *,
    version_text: str | None = None,
) -> UUID:
    """Saves a link on a model. The same address on the same model is kept once."""
    model = get_model(session, model_id, lock=True)
    existing = find_source(session, model.id, url)

    if existing is not None:
        return existing

    before = rows_of(session, [model.id])
    label = text_or_none(label)
    version_text = text_or_none(version_text)
    link = save_link(session, model.id, url, label, version_text)
    changes = {"url": change(None, link.url)}

    if label:
        changes["label"] = change(None, label)

    if version_text:
        changes["version"] = change(None, version_text)

    words = history_text.link_added(model_item(model), link.url)
    _log_source(session, actor, model, link.id, words, changes, before)

    return link.id


def update_source(
    session: Session,
    actor: Actor,
    link_id: UUID,
    url: str,
    label: str | None,
    *,
    version_text: str | None = None,
) -> UUID | None:
    """Replaces the address, its label and the version of the file on that page.

    Returns its entry in the history. None: nothing changed.
    """
    locked = _lock_link(session, link_id)

    if locked is None:
        raise NotFoundError("This link does not exist.")

    model, link = locked
    url = check_url(url)
    label = text_or_none(label)
    old_label = text_or_none(link.label)
    version_text = text_or_none(version_text)

    if (url, label, version_text) == (link.url, old_label, link.version_text):
        return None

    clash = session.scalar(
        select(SourceLink.id).where(
            SourceLink.model_id == model.id,
            SourceLink.url_key == url_key(url),
            SourceLink.id != link.id,
        )
    )

    if clash is not None:
        raise ConflictError("This model already has that link.")

    before = rows_of(session, [model.id])
    urls = (link.url, url)
    changes = {"url": change(*urls)} if link.url != url else {}
    details = []

    if label != old_label:
        changes["label"] = change(old_label, label)
        details.append(FieldChange("label", old_label, label))

    if version_text != link.version_text:
        changes["version"] = change(link.version_text, version_text)
        details.append(FieldChange("version", link.version_text, version_text))

    if url != link.url:
        # Whether the new address works is not known yet.
        link.not_working_since = None

    link.url = url
    link.url_key = url_key(url)
    link.label = label
    link.version_text = version_text
    words = history_text.link_changed(model_item(model), urls=urls, details=details)

    return _log_source(session, actor, model, link.id, words, changes, before)


def mark_source(session: Session, actor: Actor, link_id: UUID, *, is_working: bool) -> UUID | None:
    """The owner says whether the address still works. The app never opens it to find out."""
    locked = _lock_link(session, link_id)

    if locked is None:
        raise NotFoundError("This link does not exist.")

    model, link = locked

    if is_working == (link.not_working_since is None):
        return None

    before = rows_of(session, [model.id], tables=("link",))
    link.not_working_since = None if is_working else utc_now()
    session.flush()
    item = model_item(model)
    words = history_page_text.link_marked(item, link.url, not_working_since=link.not_working_since)

    return log(
        session,
        actor,
        "source.marked",
        item,
        words.sentence,
        words.detail,
        models=[item],
        before=before,
        changes={"is_working": change(not is_working, is_working)},
        facts={"link_id": str(link.id)},
        changed_values=[link_value(link.id)],
    )


def remove_source(session: Session, actor: Actor, link_id: UUID) -> UUID | None:
    """Returns its entry in the history. None: it was gone already."""
    locked = _lock_link(session, link_id)

    if locked is None:
        return None

    model, link = locked
    before = rows_of(session, [model.id])
    words = history_text.link_removed(model_item(model), link.url)
    changes = {"url": change(link.url, None)}

    if link.label:
        changes["label"] = change(link.label, None)

    session.delete(link)
    session.flush()

    return _log_source(session, actor, model, link_id, words, changes, before)

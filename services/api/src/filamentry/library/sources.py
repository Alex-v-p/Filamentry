"""Saved web addresses of models. They are stored and shown, never fetched."""

from dataclasses import dataclass
from pathlib import PurePosixPath
from urllib.parse import unquote, urlsplit
from uuid import UUID

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.core.errors import ConflictError, NotFoundError
from filamentry.library.indexing import reindex
from filamentry.library.models import Alias, Model, ModelFile, SourceLink
from filamentry.library.records import get_model, log
from filamentry.library.text import check_url, fold, url_key, words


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


def _file_name_words(name: str) -> set[str]:
    # Version and plate markers say nothing about which model a file belongs to.
    return {word for word in words(PurePosixPath(name).stem) if len(word) > 2}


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


def _get_link(session: Session, link_id: UUID) -> SourceLink:
    link = session.get(SourceLink, link_id)

    if link is None:
        raise NotFoundError("This link does not exist.")

    return link


def _log_source(
    session: Session, actor: Actor, model: Model, before: object, after: object
) -> None:
    log(
        session,
        actor,
        "source.updated",
        "model",
        model.id,
        f"Changed the source links of “{model.name}”",
        label=model.name,
        changes={"url": {"from": before, "to": after}},
    )
    reindex(session, model.id)


def find_source(session: Session, model_id: UUID, url: str) -> UUID | None:
    """The link of this model that has the address already, however it is written."""
    return session.scalar(
        select(SourceLink.id).where(
            SourceLink.model_id == model_id, SourceLink.url_key == url_key(url)
        )
    )


def add_source(
    session: Session, actor: Actor, model_id: UUID, url: str, label: str | None = None
) -> UUID:
    """Saves a link on a model. The same address on the same model is kept once."""
    model = get_model(session, model_id, lock=True)
    url = check_url(url)
    existing = find_source(session, model.id, url)

    if existing is not None:
        return existing

    link = SourceLink(model_id=model.id, url=url, url_key=url_key(url), label=label)
    session.add(link)
    _log_source(session, actor, model, None, url)

    return link.id


def update_source(
    session: Session, actor: Actor, link_id: UUID, url: str, label: str | None
) -> None:
    link = _get_link(session, link_id)
    model = get_model(session, link.model_id, lock=True)
    url = check_url(url)

    if (url, label) == (link.url, link.label):
        return

    clash = session.scalar(
        select(SourceLink.id).where(
            SourceLink.model_id == model.id,
            SourceLink.url_key == url_key(url),
            SourceLink.id != link.id,
        )
    )

    if clash is not None:
        raise ConflictError("This model already has that link.")

    before = link.url
    link.url = url
    link.url_key = url_key(url)
    link.label = label
    _log_source(session, actor, model, before, url)


def remove_source(session: Session, actor: Actor, link_id: UUID) -> None:
    link = session.get(SourceLink, link_id)

    if link is None:
        return

    model = get_model(session, link.model_id, lock=True)
    before = link.url
    session.delete(link)
    session.flush()
    _log_source(session, actor, model, before, None)

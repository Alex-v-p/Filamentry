"""Search and ranking on the handover catalogue, without any AI (H42d, T1)."""

import io
import json
import uuid
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.library import service as library
from filamentry.library.contracts import (
    FileRole,
    FitResult,
    FitState,
    GeometryFacts,
    ImportedPrint,
    LibraryQuery,
    NewModel,
    NewModelFile,
    NewRevision,
    PrintOutcome,
    ResultChoice,
    SuggestionOrigin,
    TagSuggestion,
)
from filamentry.library.views import model_detail

pytestmark = pytest.mark.postgres

VERDICTS = {
    "poor fit": FitResult.POOR_FIT,
    "fit confirmed": FitResult.FIT_CONFIRMED,
    "failed": FitResult.FAILED,
}


def load_catalogue(session: Session, fixtures: Path) -> dict[str, uuid.UUID]:
    """The handover's example library, entered the way a seed would."""
    ids = {}

    for entry in json.loads((fixtures / "catalogue.json").read_text()):
        model = library.create_model(
            session,
            OWNER,
            NewModel(
                name=entry["name"],
                origin=entry["origin"],
                source_url=entry.get("source_url"),
                licence=entry.get("license"),
                tags=tuple(entry["tags"]),
                aliases=tuple(entry["aliases"]),
                collections=(entry["collection"],),
            ),
        )
        ids[entry["id"]] = model.model_id
        revisions = {}

        for version in entry["versions"]:
            revision_id = library.add_revision(
                session,
                OWNER,
                NewRevision(
                    model.part_id,
                    version["id"],
                    notes=version.get("note"),
                    fit=VERDICTS.get(version.get("result", ""), FitResult.UNTESTED),
                ),
            )
            revisions[version["id"]] = revision_id

            if "file" in version:
                stored = library.store_file(session, io.BytesIO(version["file"].encode()))
                library.attach_file(
                    session,
                    OWNER,
                    NewModelFile(
                        model.model_id,
                        revision_id,
                        stored.id,
                        Path(version["file"]).name,
                        FileRole.MODEL,
                    ),
                )

        for proposal in entry["ai_proposals"]:
            library.suggest_tag(
                session,
                TagSuggestion(
                    SuggestionOrigin.SAMPLE_AI, model.model_id, proposal, {}, uuid.uuid4()
                ),
            )

        last = entry["last_print"]

        if last:
            library.record_imported_print(
                session,
                ImportedPrint(
                    revision_id=revisions[last["version"]],
                    outcome=PrintOutcome(last["outcome"]),
                    printer_name=last["printer"],
                    material=last["material"],
                    grams=Decimal(str(last["grams"])),
                ),
            )

    return ids


@pytest.fixture
def catalogue(session: Session, handover_fixtures: Path) -> dict[str, uuid.UUID]:
    return load_catalogue(session, handover_fixtures)


def found(session: Session, text: str) -> list[str]:
    hits, _ = library.search(session, LibraryQuery(text=text))

    return [hit.model_name for hit in hits]


@pytest.mark.parametrize(
    "text",
    [
        "muurdoorvoer",
        "the two halves around the cable in the wall",
        "the two halves that go through the wall for a network cable",
        "Find the split thing I used for a network cable through a 25 mm wall hole",
    ],
)
def test_a_remembered_design_is_found_first_with_the_revision_that_fit(
    session: Session, catalogue: dict[str, uuid.UUID], text: str
) -> None:
    hits, _ = library.search(session, LibraryQuery(text=text))

    assert hits[0].model_id == catalogue["sleeve"]
    assert [ref.revision_label for ref in hits[0].best_revisions] == ["b"]
    assert hits[0].best_revisions[0].is_proven
    assert hits[0].matched


def test_a_hit_says_which_fields_matched(session: Session, catalogue: dict[str, uuid.UUID]) -> None:
    hits, _ = library.search(session, LibraryQuery(text="muurdoorvoer"))

    assert hits[0].matched == {"alias": "muurdoorvoer"}


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("25mm", "Split Ethernet sleeve"),
        ("Sleéve", "Split Ethernet sleeve"),
        ("sleve", "Split Ethernet sleeve"),
        ("doorvoer", "Split Ethernet sleeve"),
        ("lip did not sit flat", "Split Ethernet sleeve"),
        ("disk sled", "NAS drive rail"),
        ("grilles", "Fan guard"),
        ("example.invalid", "Fan guard"),
    ],
)
def test_search_forgives_how_words_are_written(
    session: Session, catalogue: dict[str, uuid.UUID], text: str, expected: str
) -> None:
    assert found(session, text)[0] == expected


@pytest.mark.parametrize("text", ["zzzz", "the and of", "?!"])
def test_nothing_is_found_for_noise(
    session: Session, catalogue: dict[str, uuid.UUID], text: str
) -> None:
    assert found(session, text) == []


def test_one_exact_name_word_is_enough_when_nothing_matches_more(session: Session) -> None:
    library.create_model(session, OWNER, NewModel("NAS bracket"))
    library.create_model(session, OWNER, NewModel("Camera mount"))

    assert found(session, "raspberry pi bracket") == ["NAS bracket"]


def test_a_very_long_query_still_answers(session: Session, catalogue: dict[str, uuid.UUID]) -> None:
    text = "muurdoorvoer " + " ".join(f"word{index}" for index in range(100))

    assert found(session, text) == ["Split Ethernet sleeve"]


def test_a_suggested_tag_is_not_searchable_until_it_is_accepted(
    session: Session, catalogue: dict[str, uuid.UUID]
) -> None:
    assert found(session, "pyramid") == []


def test_the_rail_has_no_proven_revision(session: Session, catalogue: dict[str, uuid.UUID]) -> None:
    rail = library.parts_of(session, catalogue["rail"])[0]

    assert rail.best_revision is not None
    assert rail.best_revision.revision_label == "r2"
    assert not rail.best_revision.is_proven


def test_filters_combine(session: Session, catalogue: dict[str, uuid.UUID]) -> None:
    failed_petg = LibraryQuery(materials=("petg",), last_results=(ResultChoice.FAILED,))
    confirmed_in_storage = LibraryQuery(collections=("Storage",), fits=(FitState.FITS,))

    hits, total = library.search(session, failed_petg)

    assert (total, hits[0].model_id) == (1, catalogue["rail"])
    assert library.search(session, confirmed_in_storage) == ([], 0)


def test_unknown_sizes_never_match_a_size_filter(
    session: Session, catalogue: dict[str, uuid.UUID]
) -> None:
    stored = library.store_file(session, io.BytesIO(b"models/sleeve-b.stl"))
    library.record_geometry(
        session,
        stored.id,
        GeometryFacts(Decimal("2.5"), Decimal("2.7"), Decimal("1.2"), "cm", None, 12, 2),
    )

    hits, total = library.search(session, LibraryQuery(max_size_mm=Decimal(30)))

    assert (total, hits[0].model_id) == (1, catalogue["sleeve"])
    assert library.search(session, LibraryQuery(max_size_mm=Decimal(20))) == ([], 0)


def test_archived_models_are_hidden_until_asked_for(
    session: Session, catalogue: dict[str, uuid.UUID]
) -> None:
    library.set_archived(session, OWNER, catalogue["sleeve"], True)

    assert "Split Ethernet sleeve" not in found(session, "muurdoorvoer")

    hits, _ = library.search(session, LibraryQuery(text="muurdoorvoer", include_archived=True))

    assert hits[0].model_id == catalogue["sleeve"]


def test_search_follows_an_edit_in_the_same_transaction(
    session: Session, catalogue: dict[str, uuid.UUID]
) -> None:
    library.add_tag(session, OWNER, catalogue["missing"], "Ventilatorrooster")

    assert found(session, "ventilatorrooster") == ["Fan guard"]

    library.remove_tag(session, OWNER, catalogue["missing"], "ventilatorrooster")

    assert found(session, "ventilatorrooster") == []


def test_replaying_the_seed_keeps_the_owners_decisions(
    session: Session, catalogue: dict[str, uuid.UUID]
) -> None:
    def propose(model: str, tag: str) -> uuid.UUID:
        proposal_id = uuid.uuid4()
        library.suggest_tag(
            session,
            TagSuggestion(SuggestionOrigin.SAMPLE_AI, catalogue[model], tag, {}, proposal_id),
        )

        return proposal_id

    library.decide_tag(session, OWNER, propose("sleeve", "cable management"), accept=True)
    library.decide_tag(session, OWNER, propose("rail", "bracket"), accept=False)
    rail = model_detail(session, catalogue["rail"])

    propose("sleeve", "cable management")
    propose("rail", "bracket")
    library.record_imported_print(
        session,
        ImportedPrint(
            revision_id=rail.parts[0].revisions[0].id,
            outcome=PrintOutcome.FAILED,
            printer_name="bench",
            material="PETG",
            grams=Decimal("23.1"),
        ),
    )

    sleeve_tags = {tag.tag: tag.state for tag in model_detail(session, catalogue["sleeve"]).tags}

    assert sleeve_tags["cable management"] == "accepted"
    assert model_detail(session, catalogue["rail"]) == rail


def test_identical_files_are_pointed_out_and_both_models_stay(
    session: Session, catalogue: dict[str, uuid.UUID]
) -> None:
    [same] = model_detail(session, catalogue["demo"]).same_file_as

    assert (same.model_id, same.collections) == (catalogue["other"], ["Incoming"])

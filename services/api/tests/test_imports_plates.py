import csv
from decimal import Decimal
from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.core.errors import ConflictError
from filamentry.core.signals import Provenance
from filamentry.imports import decisions, linking, service
from filamentry.imports.attaching import QuestionKind
from filamentry.imports.contracts import (
    ChannelRequirement,
    ExternalJobHint,
    ImportTarget,
    ImportTargetKind,
    NewPlate,
    PlateContent,
    PlateQuery,
)
from filamentry.library import service as library
from filamentry.library.contracts import NewModel, NewPart, NewRevision, PartKind
from tests.test_imports_support import (
    Importer,
    LibraryNotes,
    export,
    fake_reader,
    importer,
    library_notes,
    plate,
    project,
)

__all__ = ["fake_reader", "importer", "library_notes"]

pytestmark = pytest.mark.postgres

RAIL_PLATES = ("03", "07", "08", "09")
PART_OF_PLATE = {
    "01": "Clip and sleeve tests",
    "02": "Four-bay gauge",
    "04": "Frame",
    "05": "Rear sleeve",
    "06": "Front hood and grille",
    "10": "Lower panel",
    "11": "Upper panel",
    "12": "Nut holder",
} | dict.fromkeys(RAIL_PLATES, "Drive rail")


KINDS = {
    "Clip and sleeve tests": PartKind.TEST,
    "Four-bay gauge": PartKind.TEST,
    "Nut holder": PartKind.OPTIONAL,
}


def enclosure(session: Session, fixtures: Path) -> tuple[UUID, dict[str, UUID]]:
    """The 12 plates of plates.csv, entered by hand under one model with nine parts."""
    model = library.create_model(session, OWNER, NewModel(name="NAS enclosure"))
    revisions: dict[str, UUID] = {}

    for name in dict.fromkeys(PART_OF_PLATE[key] for key in sorted(PART_OF_PLATE)):
        part_id = library.add_part(
            session,
            OWNER,
            NewPart(
                model.model_id,
                name,
                quantity=8 if name == "Drive rail" else 1,
                kind=KINDS.get(name, PartKind.NEEDED),
            ),
        )
        revisions[name] = library.add_revision(
            session, OWNER, NewRevision(part_id=part_id, label="v1")
        )

    with (fixtures / "plates.csv").open() as source:
        for row in csv.DictReader(source):
            copies = 2 if row["plate"] in RAIL_PLATES else 1
            new = NewPlate(
                model_id=model.model_id,
                name=row["name"],
                slicer_plate_id=row["plate"],
                contents=(PlateContent(revisions[PART_OF_PLATE[row["plate"]]], copies),),
                channels=(
                    ChannelRequirement(
                        1, row["material"], row["colour"], None, Decimal(row["estimate_g"])
                    ),
                ),
                total_grams=Decimal(row["estimate_g"]),
                duration_s=int(row["duration_s"]),
                provenance=Provenance.SLICER,
                source_key=f"demo:enclosure:{row['plate']}",
            )
            service.create_plate(session, OWNER, new)

    return model.model_id, revisions


def test_the_enclosure_rail_is_on_four_plates_with_two_copies_each(
    session: Session, handover_fixtures: Path, library_notes: LibraryNotes
) -> None:
    model_id, revisions = enclosure(session, handover_fixtures)

    rail_plates = service.plates_for_revision(session, revisions["Drive rail"])
    totals = service.totals_for_model(session, model_id)

    assert [p.slicer_plate_id for p in rail_plates] == list(RAIL_PLATES)
    assert sum(content.copies for p in rail_plates for content in p.contents) == 8
    assert (totals.known_grams, totals.known_duration_s) == (Decimal("1110.57"), 290_404)
    assert len(revisions) == 9


def test_creating_a_plate_again_with_the_same_source_key_changes_nothing(
    session: Session, handover_fixtures: Path, library_notes: LibraryNotes
) -> None:
    model_id, _revisions = enclosure(session, handover_fixtures)
    new = NewPlate(model_id, "Other", (), source_key="demo:enclosure:01")

    first_id = service.plates_for_model(session, model_id)[0].plate_id

    assert service.create_plate(session, OWNER, new) == first_id
    assert len(service.plates_for_model(session, model_id)) == 12


def test_a_manual_estimate_stands_beside_the_slicers_and_the_owner_can_go_back(
    importer: Importer, session_factory: sessionmaker[Session]
) -> None:
    record = importer.one("a.3mf", b"a", project(plate("1", grams="10", seconds=100)))

    with session_factory() as session, session.begin():
        (before,) = service.plates_for_model(session, record.model_id)
        service.set_manual_estimate(
            session,
            OWNER,
            before.plate_id,
            channels=(),
            total_grams=Decimal(12),
            duration_s=None,
        )
        (manual_now,) = service.plates_for_model(session, record.model_id)
        assert before.estimate_id is not None
        service.accept_estimate(session, OWNER, before.estimate_id)
        (back,) = service.plates_for_model(session, record.model_id)

    assert manual_now.estimate_provenance is Provenance.MANUAL
    assert (manual_now.total_grams, manual_now.duration_s) == (Decimal(12), None)
    assert (back.estimate_provenance, back.total_grams) == (Provenance.SLICER, Decimal(10))


def test_contents_from_a_file_cannot_be_edited_by_hand(
    importer: Importer, session_factory: sessionmaker[Session]
) -> None:
    record = importer.one("a.3mf", b"a", project(plate("1", objects=["a"])))

    with session_factory() as session:
        (only,) = service.plates_for_model(session, record.model_id)

        with pytest.raises(ConflictError):
            service.set_plate_contents(session, OWNER, only.plate_id, 1, [])


def test_objects_are_proposed_as_parts_and_linked_after_one_confirmation(
    importer: Importer, session_factory: sessionmaker[Session]
) -> None:
    record = importer.one(
        "kit.3mf",
        b"kit",
        project(
            plate("1", objects=["frame"]),
            plate("2", objects=["rail_1", "rail_2"]),
            plate("3", objects=["rail (3)", "rail (4)"]),
        ),
    )
    proposal = record.question["parts"]

    assert record.question["kind"] == QuestionKind.PARTS
    assert {(p["name"], p["quantity"]) for p in proposal} == {("frame", 1), ("rail", 4)}

    choices = [
        linking.PartChoice(p["name"], p["quantity"], PartKind.NEEDED, tuple(p["object_keys"]))
        for p in proposal
    ]

    with session_factory() as session, session.begin():
        decisions.confirm_parts(session, OWNER, record.id, record.version, choices)

    with session_factory() as session:
        plates = service.plates_for_model(session, record.model_id)
        found = library.parts_of(session, record.model_id)

    assert {(p.name, p.quantity) for p in found} == {("frame", 1), ("rail", 4)}
    assert [sum(c.copies for c in p.contents) for p in plates] == [1, 2, 2]
    assert not any(p.unassigned_objects for p in plates)


def test_a_single_object_needs_no_parts_question(importer: Importer, session: Session) -> None:
    record = importer.one("a.3mf", b"a", project(plate("1", objects=["sleeve"])))

    (only,) = service.plates_for_model(session, record.model_id)

    assert record.question is None
    assert [c.copies for c in only.contents] == [1]


def test_only_an_identical_and_unique_payload_is_an_exact_match(
    importer: Importer, session: Session
) -> None:
    digest = "a" * 64
    sliced = plate(
        "1", "Cable clip", grams="5", seconds=600, has_slice=True, printable=True, digest=digest
    )
    importer.one("clip.gcode.3mf", b"one", project(sliced))
    hint = ExternalJobHint("something else", payload_sha256=digest)

    (match,) = service.match_candidates(session, hint)
    assert match.exact

    importer.one("copy.3mf", b"two", project(sliced, shape="second"))
    session.rollback()

    matches = service.match_candidates(session, hint)

    assert len(matches) == 2
    assert not any(m.exact for m in matches)


def test_names_and_duration_suggest_a_plate_without_being_exact(
    importer: Importer, session: Session
) -> None:
    importer.one("a.3mf", b"a", project(plate("1", "Cable clip", grams="5", seconds=600)))

    (match,) = service.match_candidates(session, ExternalJobHint("cable_clip", duration_s=610))

    assert not match.exact
    assert match.reasons
    assert service.match_candidates(session, ExternalJobHint("unrelated vase")) == []


def test_plates_without_an_estimate_are_listed_apart_from_the_matches(
    importer: Importer, session: Session
) -> None:
    importer.one(
        "a.3mf",
        b"a",
        project(
            plate("1", grams="10", seconds=100), plate("2", grams="90", seconds=100), plate("3")
        ),
    )

    result = service.find_plates(session, PlateQuery(material="petg", max_grams=Decimal(50)))

    assert [p.slicer_plate_id for p in result.matching] == ["1"]
    assert [p.slicer_plate_id for p in result.missing_estimate] == ["3"]


def test_a_slice_for_one_revision_counts_one_copy_of_it(
    importer: Importer, session_factory: sessionmaker[Session]
) -> None:
    first = importer.one("a.3mf", b"a", project())

    revision_id: UUID = first.revision_id
    target = ImportTarget(ImportTargetKind.REVISION, revision_id=revision_id)

    importer.one("a.gcode", b"g", export(plate("1", grams="3", seconds=9)), target)

    with session_factory() as session:
        (only,) = service.plates_for_revision(session, revision_id)

    assert [c.copies for c in only.contents] == [1]

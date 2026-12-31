"""Names of revisions, and deleting one (D2, "Revision in use" and "Limits and validation")."""

import pytest
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.errors import ConflictError
from filamentry.library import service as library
from filamentry.library.contracts import NewPart
from tests.test_library_page_support import FAILED, Sleeve, entry_count


@pytest.mark.parametrize(
    ("labels", "offered"),
    [
        ([], "1"),
        (["b"], "c"),
        (["B"], "C"),
        (["7"], "8"),
        (["r2"], "r3"),
        (["v1.9"], "v1.10"),
        (["a", "wide"], "3"),
        (["z"], "2"),
        # Taken already, whatever the capitals are.
        (["C", "b"], "d"),
        (["2", "wide"], "3"),
    ],
)
def test_the_name_that_is_offered(labels: list[str], offered: str) -> None:
    assert library.next_revision_label(labels) == offered


@pytest.mark.postgres
def test_a_name_is_taken_whatever_its_capitals_are(session: Session) -> None:
    sleeve = Sleeve(session, "a", "b")

    with pytest.raises(ConflictError) as refused:
        sleeve.add("B")

    assert (refused.value.code, refused.value.context) == ("label_taken", {"suggestion": "c"})


@pytest.mark.postgres
def test_renaming_to_a_taken_name_is_refused(session: Session) -> None:
    sleeve = Sleeve(session, "a", "b")

    with pytest.raises(ConflictError) as refused:
        library.update_revision(
            session,
            OWNER,
            sleeve.revisions["b"],
            version=sleeve.version("b"),
            label="A",
            notes=None,
            archived=False,
        )

    assert refused.value.code == "label_taken"


@pytest.mark.postgres
def test_a_deleted_revision_gives_its_name_free(session: Session) -> None:
    sleeve = Sleeve(session, "a", "b")
    deleted = sleeve.revisions["b"]
    library.delete_revision(session, OWNER, deleted)

    sleeve.add("B")

    with pytest.raises(ConflictError) as refused:
        library.update_revision(
            session, OWNER, deleted, version=2, label="b", notes=None, archived=False
        )

    assert refused.value.code == "label_taken"


@pytest.mark.postgres
def test_merging_parts_keeps_names_apart_by_more_than_capitals(session: Session) -> None:
    sleeve = Sleeve(session, "A")
    library.update_part(session, OWNER, sleeve.part_id, name="Left")
    right = library.add_part(session, OWNER, NewPart(sleeve.id, "Right"))
    left, sleeve.part_id = sleeve.part_id, right
    sleeve.add("a")

    library.merge_parts(session, OWNER, right, left)

    [part] = library.model_context(session, sleeve.id).parts
    assert [one.ref.revision_label for one in part.revisions] == ["A", "a (Right)"]


@pytest.mark.postgres
def test_a_revision_with_prints_and_the_last_one_stay(session: Session) -> None:
    sleeve = Sleeve(session, "a", "b")
    sleeve.printed("a", FAILED)
    assert sleeve.card("a").delete_refusal == "has_prints"

    with pytest.raises(ConflictError) as printed:
        library.delete_revision(session, OWNER, sleeve.revisions["a"])

    assert printed.value.code == "has_prints"

    lid = Sleeve(session, "1", name="Lid")
    assert lid.card("1").delete_refusal == "last_revision"

    with pytest.raises(ConflictError) as last:
        library.delete_revision(session, OWNER, lid.revisions["1"])

    assert last.value.code == "last_revision"


@pytest.mark.postgres
def test_deleting_twice_deletes_once(session: Session) -> None:
    sleeve = Sleeve(session, "a", "b")
    library.delete_revision(session, OWNER, sleeve.revisions["b"])
    entries = entry_count(session)

    library.delete_revision(session, OWNER, sleeve.revisions["b"])

    assert entry_count(session) == entries
    assert [card.label for card in sleeve.page.revisions] == ["a"]

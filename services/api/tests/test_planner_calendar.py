"""The calendar file with the visits of the accepted plan (docs/design/D5.md, "Calendar file")."""

import re

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from filamentry.core.errors import ConflictError
from filamentry.planner.calendar_file import calendar_file
from tests.planner_scene import accepted_plan, open_project
from tests.test_planner_follow_page import with_a_repeat

pytestmark = pytest.mark.postgres


def values_of(text: str, name: str) -> list[str]:
    unfolded = text.replace("\r\n ", "")

    return re.findall(rf"^{name}:(.*)\r$", unfolded, flags=re.MULTILINE)


def test_every_visit_is_one_entry_that_a_new_download_replaces(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    accepted_plan(session, monkeypatch)
    file = calendar_file(session)
    again = calendar_file(session)

    assert file.name == "nas-enclosure-visits.ics"
    assert file.text.count("BEGIN:VEVENT") == 7
    # From the first swap of the visit to the end of the last, in UTC.
    assert (values_of(file.text, "DTSTART")[0], values_of(file.text, "DTEND")[0]) == (
        "20260115T170000Z",
        "20260115T193900Z",
    )
    assert values_of(file.text, "SUMMARY")[0].startswith("Swap plates: Clip and sleeve tests and 1")
    assert values_of(file.text, "UID") == values_of(again.text, "UID")
    assert len(set(values_of(file.text, "UID"))) == 7
    assert all(len(line.encode()) <= 75 for line in file.text.split("\r\n"))
    # No weights of spools in it.
    assert not re.search(r"\d g\b", file.text)


def test_what_comes_after_a_repeat_is_marked_as_tentative(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Criterion 11."""
    scene = accepted_plan(session, monkeypatch)
    scene.set_clock("2026-01-16 07:05")
    scene.finish("01")
    scene.finish("02")
    with_a_repeat(scene, duration_s=7791)
    text = calendar_file(session).text
    titles = values_of(text, "SUMMARY")

    assert not titles[0].endswith("(tentative)")
    assert titles[-1].endswith("(tentative)")
    assert "(tentative)" in values_of(text, "DESCRIPTION")[-1]


def test_without_an_accepted_plan_there_is_no_file(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    open_project(session, monkeypatch)

    with pytest.raises(ConflictError) as refused:
        calendar_file(session)

    assert refused.value.code == "no_accepted_plan"


def test_the_file_is_downloaded_as_a_calendar(
    session: Session, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    accepted_plan(session, monkeypatch)
    session.commit()
    answer = client.get("/api/v1/planner/calendar.ics")

    assert answer.status_code == 200
    assert answer.headers["content-type"].startswith("text/calendar")
    assert "nas-enclosure-visits.ics" in answer.headers["content-disposition"]

"""The inbox before it is built: it says so, and its fixed paths are not taken for an alert."""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

pytestmark = pytest.mark.postgres


@pytest.mark.parametrize(
    "path",
    [
        "/inbox?kind=camera&kind=status&from=2026-01-01&to=2026-01-14",
        "/inbox/watched",
        f"/inbox/{uuid4()}",
        "/alerts/picture-keeping",
        "/alerts/picture-keeping/preview?keep_pictures_s=86400",
        f"/alerts/pictures/{uuid4()}",
    ],
)
def test_a_part_that_is_not_built_says_so(client: TestClient, path: str) -> None:
    answer = client.get(f"/api/v1{path}")

    assert (answer.status_code, answer.json()["code"]) == (501, "not_built_yet")

"""Task 1 tests: the Story API with a fake fetch_stories (no Jira calls)."""

from __future__ import annotations

import pytest

from backend.api.stories import fake_fetch_stories, get_story_fetcher
from backend.main import app
from backend.models import StoryModel
from backend.schemas import Story
from tests.conftest import SITE_ID, auth_header, expire_tokens


class RecordingFetcher:
    """Fake fetch_stories that records how it was called."""

    def __init__(self, stories: list[Story] | None = None, error: Exception | None = None):
        self.stories = stories
        self.error = error
        self.calls: list[tuple[str, str, str]] = []

    def __call__(self, project_key: str, access_token: str, cloud_id: str) -> list[Story]:
        self.calls.append((project_key, access_token, cloud_id))
        if self.error:
            raise self.error
        if self.stories is not None:
            return self.stories
        return fake_fetch_stories(project_key, access_token, cloud_id)


@pytest.fixture
def fetcher(client) -> RecordingFetcher:
    fake = RecordingFetcher()
    app.dependency_overrides[get_story_fetcher] = lambda: fake
    return fake


def test_story_endpoints_need_login(client):
    assert client.post("/stories/sync", json={"project_key": "KAN"}).status_code == 401
    assert client.get("/stories").status_code == 401
    assert client.get("/stories/KAN-1").status_code == 401


def test_sync_imports_with_the_users_own_jira_access(client, lead_token, fetcher, session):
    response = client.post(
        "/stories/sync", json={"project_key": "KAN"}, headers=auth_header(lead_token)
    )
    assert response.status_code == 200
    assert response.json() == {
        "project_key": "KAN",
        "imported": 2,
        "keys": ["KAN-1", "KAN-2"],
    }

    project_key, access_token, cloud_id = fetcher.calls[0]
    assert (project_key, cloud_id) == ("KAN", SITE_ID)
    assert access_token.startswith("access-lead-")

    me = client.get("/auth/me", headers=auth_header(lead_token)).json()
    rows = session.query(StoryModel).all()
    assert {row.imported_by_id for row in rows} == {me["id"]}


def test_sync_refreshes_an_expired_token_first(
    client, lead_token, fetcher, atlassian, session
):
    me = client.get("/auth/me", headers=auth_header(lead_token)).json()
    expire_tokens(session, me["id"])
    response = client.post(
        "/stories/sync", json={"project_key": "KAN"}, headers=auth_header(lead_token)
    )
    assert response.status_code == 200
    assert len(atlassian.refresh_calls) == 1
    assert fetcher.calls[0][1].startswith("access-lead-")


def test_sync_twice_updates_instead_of_duplicating(client, lead_token, fetcher):
    headers = auth_header(lead_token)
    client.post("/stories/sync", json={"project_key": "KAN"}, headers=headers)
    fetcher.stories = [Story(key="KAN-1", title="Renamed", acceptance_criteria=["x"])]
    client.post("/stories/sync", json={"project_key": "KAN"}, headers=headers)

    stories = client.get("/stories", headers=headers).json()
    assert [s["key"] for s in stories] == ["KAN-1", "KAN-2"]
    assert stories[0]["title"] == "Renamed"


def test_list_and_get_stories(client, lead_token, fetcher):
    headers = auth_header(lead_token)
    client.post("/stories/sync", json={"project_key": "KAN"}, headers=headers)

    stories = client.get("/stories", headers=headers).json()
    assert len(stories) == 2
    one = client.get("/stories/KAN-1", headers=headers)
    assert one.status_code == 200
    assert Story(**one.json()) == fake_fetch_stories("KAN", "", "")[0]
    assert client.get("/stories/KAN-404", headers=headers).status_code == 404


def test_sync_reports_connector_failure(client, lead_token, fetcher):
    fetcher.error = RuntimeError("Jira denied access to this project.")
    response = client.post(
        "/stories/sync", json={"project_key": "KAN"}, headers=auth_header(lead_token)
    )
    assert response.status_code == 502
    assert "denied" in response.json()["detail"]


def test_sync_requires_sign_in_again_when_refresh_fails(
    client, lead_token, fetcher, atlassian, session
):
    me = client.get("/auth/me", headers=auth_header(lead_token)).json()
    expire_tokens(session, me["id"])
    atlassian.refresh_fails = True
    response = client.post(
        "/stories/sync", json={"project_key": "KAN"}, headers=auth_header(lead_token)
    )
    assert response.status_code == 401
    assert fetcher.calls == []


def test_sync_validates_project_key(client, lead_token, fetcher):
    response = client.post(
        "/stories/sync", json={"project_key": ""}, headers=auth_header(lead_token)
    )
    assert response.status_code == 422


def test_default_fetcher_is_the_fake_until_the_connector_exists():
    fetch = get_story_fetcher()
    assert len(fetch("KAN", "token", "cloud")) >= 1

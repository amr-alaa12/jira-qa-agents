"""Task 1 tests: the Story API with a fake fetch_stories (no Jira calls)."""

from __future__ import annotations

import pytest

from backend.api.stories import get_story_fetcher
from backend.jira_connector import fetch_stories
from backend.main import app
from backend.schemas import Story
from tests.conftest import OTHER_SITE_ID, SITE_ID, auth_header, expire_tokens, sign_in


def fake_fetch_stories(project_key: str, access_token: str, cloud_id: str) -> list[Story]:
    """Two stories, without calling Jira."""
    return [
        Story(
            key=f"{project_key}-1",
            title="User can sign in",
            description="As a user I want to sign in so that I can see my work.",
            acceptance_criteria=[
                "Valid credentials open the dashboard",
                "Invalid credentials show an error message",
            ],
            priority="High",
            story_points=3,
            status="To Do",
        ),
        Story(
            key=f"{project_key}-2",
            title="User can reset the password",
            description="As a user I want to reset my password if I forget it.",
            acceptance_criteria=["A reset link is emailed to a registered address"],
            priority="Medium",
            story_points=2,
            status="To Do",
        ),
    ]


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


def test_sync_imports_with_the_users_own_jira_access(client, lead_token, fetcher, db):
    response = client.post(
        "/stories/sync", json={"project_key": "KAN"}, headers=auth_header(lead_token)
    )
    assert response.status_code == 200
    assert response.json() == {
        "project_key": "KAN",
        "site_id": SITE_ID,
        "imported": 2,
        "keys": ["KAN-1", "KAN-2"],
    }

    project_key, access_token, cloud_id = fetcher.calls[0]
    assert (project_key, cloud_id) == ("KAN", SITE_ID)
    assert access_token.startswith("access-lead-")

    me = client.get("/auth/me", headers=auth_header(lead_token)).json()
    docs = list(db["stories"].find())
    assert {doc["imported_by_id"] for doc in docs} == {me["id"]}


def test_sync_refreshes_an_expired_token_first(
    client, lead_token, fetcher, atlassian, db
):
    me = client.get("/auth/me", headers=auth_header(lead_token)).json()
    expire_tokens(db, me["id"])
    response = client.post(
        "/stories/sync", json={"project_key": "KAN"}, headers=auth_header(lead_token)
    )
    assert response.status_code == 200
    assert len(atlassian.refresh_calls) == 1
    assert fetcher.calls[0][1].startswith("access-lead-")


def test_resync_updates_and_hides_stories_no_longer_in_jira(
    client, lead_token, fetcher, db
):
    headers = auth_header(lead_token)
    client.post("/stories/sync", json={"project_key": "KAN"}, headers=headers)
    fetcher.stories = [Story(key="KAN-1", title="Renamed", acceptance_criteria=["x"])]
    client.post("/stories/sync", json={"project_key": "KAN"}, headers=headers)

    stories = client.get("/stories", headers=headers).json()
    assert [s["key"] for s in stories] == ["KAN-1"]  # KAN-2 left the user's Jira
    assert stories[0]["title"] == "Renamed"
    assert db["stories"].count_documents({}) == 2  # updated, never duplicated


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
    client, lead_token, fetcher, atlassian, db
):
    me = client.get("/auth/me", headers=auth_header(lead_token)).json()
    expire_tokens(db, me["id"])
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


def test_the_api_reads_stories_from_the_real_connector():
    assert get_story_fetcher() is fetch_stories


class PerUserFetcher:
    """Fake Jira where each person's account can see different stories."""

    def __init__(self, stories_by_user: dict[str, list[Story]]):
        self.stories_by_user = stories_by_user

    def __call__(self, project_key: str, access_token: str, cloud_id: str) -> list[Story]:
        owner = access_token.split("-")[1]  # fake tokens look like access-<user>-<n>
        return self.stories_by_user[owner]


def test_each_user_sees_only_stories_from_their_own_jira(
    client, admin_token, lead_token
):
    shared = Story(key="KAN-1", title="Shared story")
    app.dependency_overrides[get_story_fetcher] = lambda: PerUserFetcher(
        {
            "admin": [shared, Story(key="KAN-2", title="Only the admin can see this")],
            "lead": [shared, Story(key="KAN-3", title="Only the lead can see this")],
        }
    )
    admin, lead = auth_header(admin_token), auth_header(lead_token)
    client.post("/stories/sync", json={"project_key": "KAN"}, headers=admin)
    client.post("/stories/sync", json={"project_key": "KAN"}, headers=lead)

    assert [s["key"] for s in client.get("/stories", headers=admin).json()] == [
        "KAN-1",
        "KAN-2",
    ]
    assert [s["key"] for s in client.get("/stories", headers=lead).json()] == [
        "KAN-1",
        "KAN-3",
    ]
    assert client.get("/stories/KAN-2", headers=lead).status_code == 404
    assert client.get("/stories/KAN-3", headers=lead).status_code == 200


def test_user_who_never_synced_sees_no_stories(client, admin_token, lead_token, fetcher):
    client.post(
        "/stories/sync", json={"project_key": "KAN"}, headers=auth_header(admin_token)
    )
    assert client.get("/stories", headers=auth_header(lead_token)).json() == []
    assert client.get("/stories/KAN-1", headers=auth_header(lead_token)).status_code == 404


class PerSiteFetcher:
    """fetch_stories whose stories depend on the Jira site asked for."""

    def __call__(self, project_key: str, access_token: str, cloud_id: str) -> list[Story]:
        return [Story(key=f"{project_key}-1", title=f"From {cloud_id}")]


def test_sync_and_read_stories_per_jira_site(client, atlassian, open_sign_in):
    app.dependency_overrides[get_story_fetcher] = PerSiteFetcher
    token = sign_in(client, atlassian, "lead", "acc-lead", "lead@example.com")["access_token"]
    headers = auth_header(token)

    default = client.post("/stories/sync", json={"project_key": "KAN"}, headers=headers)
    assert default.json()["site_id"] == OTHER_SITE_ID
    chosen = client.post(
        "/stories/sync", json={"project_key": "KAN", "site_id": SITE_ID}, headers=headers
    )
    assert chosen.json()["site_id"] == SITE_ID

    assert len(client.get("/stories", headers=headers).json()) == 2
    one_site = client.get("/stories", params={"site_id": SITE_ID}, headers=headers).json()
    assert [s["title"] for s in one_site] == [f"From {SITE_ID}"]
    story = client.get("/stories/KAN-1", params={"site_id": SITE_ID}, headers=headers)
    assert story.json()["title"] == f"From {SITE_ID}"


def test_unknown_site_is_rejected(client, lead_token, fetcher):
    headers = auth_header(lead_token)
    sync = client.post(
        "/stories/sync", json={"project_key": "KAN", "site_id": "not-mine"}, headers=headers
    )
    assert sync.status_code == 400
    assert fetcher.calls == []
    listing = client.get("/stories", params={"site_id": "not-mine"}, headers=headers)
    assert listing.status_code == 400
    assert client.get(
        "/stories/KAN-1", params={"site_id": "not-mine"}, headers=headers
    ).status_code == 400

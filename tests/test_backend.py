"""Task 1 tests: app, repositories, Atlassian login, token refresh, roles, config."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from backend.auth import (
    STATE_COOKIE,
    JiraAccessError,
    JiraAccessService,
    NoJiraSiteError,
    select_jira_site,
)
from backend.domain import Artifact, AtlassianTokens, Feedback, Role, User
from backend.models import UserModel
from backend.repositories import (
    DEFAULT_CONFIG,
    ArtifactRepository,
    ConfigRepository,
    FeedbackRepository,
    NotFoundError,
    RunRepository,
    StoryRepository,
    UserRepository,
)
from backend.schemas import Config, Failure, RunResult, Story
from tests.conftest import SITE_ID, auth_header, expire_tokens, sign_in


# --------------------------------------------------------------------------- #
# App
# --------------------------------------------------------------------------- #
def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_openapi_lists_login_config_and_stories(client):
    paths = client.get("/openapi.json").json()["paths"]
    for path in (
        "/auth/atlassian/login",
        "/auth/atlassian/callback",
        "/config",
        "/stories/sync",
        "/stories",
        "/stories/{key}",
        "/users/{user_id}/role",
    ):
        assert path in paths


# --------------------------------------------------------------------------- #
# Repositories
# --------------------------------------------------------------------------- #
def _story(key="KAN-1", **overrides) -> Story:
    data = dict(
        key=key,
        title="Login",
        description="As a user I want to log in.",
        acceptance_criteria=["Valid login works", "Invalid login shows an error"],
        priority="High",
        story_points=3,
        status="To Do",
    )
    return Story(**(data | overrides))


def test_story_repository_crud(session):
    repo = StoryRepository(session)
    assert repo.add(_story()) == _story()
    assert repo.get("KAN-1") == _story()
    assert repo.get("KAN-404") is None

    repo.add(_story("KAN-2", story_points=None, priority=None))
    assert [s.key for s in repo.list()] == ["KAN-1", "KAN-2"]

    updated = repo.update(_story(status="Done", acceptance_criteria=["Only one"]))
    assert updated.status == "Done"
    assert repo.get("KAN-1").acceptance_criteria == ["Only one"]

    with pytest.raises(NotFoundError):
        repo.update(_story("KAN-404"))


def test_story_repository_upsert_many_inserts_and_refreshes(session):
    repo = StoryRepository(session)
    repo.add(_story(title="Old title"))
    repo.upsert_many([_story(title="New title"), _story("KAN-2")], imported_by=None)
    assert repo.get("KAN-1").title == "New title"
    assert len(repo.list()) == 2


def test_feedback_repository_crud(session):
    repo = FeedbackRepository(session)
    first = repo.add(Feedback(story_key="KAN-1", source="reviewer", track="code", text="a"))
    repo.add(Feedback(story_key="KAN-1", source="sandbox", track="tests", text="b"))
    repo.add(Feedback(story_key="KAN-2", source="human", text="c"))

    assert first.id is not None and first.created_at is not None
    assert repo.get(first.id).text == "a"
    assert repo.get(999) is None
    assert [f.text for f in repo.list("KAN-1")] == ["a", "b"]
    assert [f.text for f in repo.list("KAN-1", track="tests")] == ["b"]

    changed = repo.update(first.model_copy(update={"text": "a2"}))
    assert changed.text == "a2"
    with pytest.raises(NotFoundError):
        repo.update(Feedback(id=999, story_key="KAN-1", source="x", text="y"))


def test_run_repository_crud(session):
    repo = RunRepository(session)
    failure = Failure(test_name="test_login", message="assert 1 == 2", traceback="...")
    run = RunResult(
        story_key="KAN-1",
        run_number=1,
        passed=False,
        failures=[failure],
        environment_error=False,
        log_path="storage/runs/KAN-1/run_1.log",
    )
    assert repo.add(run) == run
    assert repo.get("KAN-1", 1) == run
    assert repo.get("KAN-1", 2) is None

    repo.add(RunResult(story_key="KAN-1", run_number=2, passed=True))
    assert [r.run_number for r in repo.list("KAN-1")] == [1, 2]

    fixed = repo.update(run.model_copy(update={"passed": True, "failures": []}))
    assert fixed.passed and fixed.failures == []
    with pytest.raises(NotFoundError):
        repo.update(RunResult(story_key="KAN-9", run_number=1, passed=True))


def test_artifact_repository_crud(session):
    repo = ArtifactRepository(session)
    tests = repo.add(Artifact(story_key="KAN-1", kind="tests", file_path="a/tests.py"))
    repo.add(Artifact(story_key="KAN-1", kind="code", file_path="a/code.py"))

    assert repo.get(tests.id).file_path == "a/tests.py"
    assert repo.get(999) is None
    assert len(repo.list("KAN-1")) == 2
    assert [a.kind for a in repo.list("KAN-1", kind="code")] == ["code"]

    moved = repo.update(tests.model_copy(update={"file_path": "b/tests.py"}))
    assert moved.file_path == "b/tests.py"
    with pytest.raises(NotFoundError):
        repo.update(Artifact(id=999, story_key="KAN-1", kind="log", file_path="x"))


def test_artifact_kind_is_validated():
    with pytest.raises(ValueError):
        Artifact(story_key="KAN-1", kind="video", file_path="x")


def test_config_repository_defaults_and_update(session):
    repo = ConfigRepository(session)
    assert repo.get() == DEFAULT_CONFIG
    new = Config(threshold=0.9, pass_runs=5, max_reruns=1, max_heals_default=2)
    assert repo.update(new) == new
    assert ConfigRepository(session).get() == new


def test_user_repository_crud_and_roles(session, cipher):
    repo = UserRepository(session, cipher)
    user = repo.add(User(id=0, atlassian_account_id="acc-1", name="Zayd", email="z@x.com"))
    assert user.id > 0 and user.role is Role.TEAM_LEAD
    assert repo.get(user.id) == user
    assert repo.get_by_account_id("acc-1") == user
    assert repo.get(999) is None

    renamed = repo.update(user.model_copy(update={"name": "Zayd A."}))
    assert renamed.name == "Zayd A."
    assert repo.set_role(user.id, Role.HUMAN_EXPERT).role is Role.HUMAN_EXPERT
    assert [u.id for u in repo.list()] == [user.id]
    with pytest.raises(NotFoundError):
        repo.set_role(999, Role.ADMIN)


def test_user_tokens_are_encrypted_at_rest(session, cipher):
    repo = UserRepository(session, cipher)
    user = repo.add(User(id=0, atlassian_account_id="acc-1", name="Zayd"))
    expires = datetime.now(timezone.utc) + timedelta(hours=1)
    repo.save_tokens(
        user.id,
        AtlassianTokens(access_token="plain-access", refresh_token="plain-refresh",
                        expires_at=expires),
    )

    row = session.get(UserModel, user.id)
    assert "plain-access" not in row.access_token_encrypted
    assert "plain-refresh" not in row.refresh_token_encrypted

    tokens = repo.get_tokens(user.id)
    assert tokens.access_token == "plain-access"
    assert tokens.refresh_token == "plain-refresh"
    assert tokens.expires_at.tzinfo is not None


def test_user_without_tokens_returns_none(session, cipher):
    repo = UserRepository(session, cipher)
    user = repo.add(User(id=0, atlassian_account_id="acc-1", name="Zayd"))
    assert repo.get_tokens(user.id) is None


# --------------------------------------------------------------------------- #
# Sign in with Atlassian
# --------------------------------------------------------------------------- #
def test_login_redirects_to_atlassian_with_state_cookie(client):
    response = client.get("/auth/atlassian/login", follow_redirects=False)
    assert response.status_code == 302
    assert response.headers["location"].startswith("https://auth.atlassian.com/authorize")
    assert "state=" in response.headers["location"]
    assert STATE_COOKIE in response.cookies


def test_callback_creates_team_lead_and_returns_jwt(client, atlassian):
    body = sign_in(client, atlassian, "lead", "acc-lead", "lead@example.com")
    assert body["token_type"] == "bearer"
    assert body["user"]["role"] == "team_lead"
    assert body["user"]["jira_site_id"] == SITE_ID  # matched JIRA_BASE_URL

    me = client.get("/auth/me", headers=auth_header(body["access_token"]))
    assert me.status_code == 200
    assert me.json()["atlassian_account_id"] == "acc-lead"


def test_admin_email_becomes_admin(client, atlassian):
    body = sign_in(client, atlassian, "admin", "acc-admin", "ADMIN@example.com")
    assert body["user"]["role"] == "admin"


def test_second_sign_in_updates_the_same_user(client, atlassian):
    first = sign_in(client, atlassian, "lead", "acc-lead", "lead@example.com")
    atlassian.profiles.clear()
    second = sign_in(client, atlassian, "lead", "acc-lead", "new@example.com")
    assert first["user"]["id"] == second["user"]["id"]
    assert second["user"]["email"] == "new@example.com"


def test_callback_rejects_forged_state(client, atlassian):
    atlassian.add_user("lead", "acc-lead", "lead@example.com")
    client.get("/auth/atlassian/login", follow_redirects=False)
    response = client.get(
        "/auth/atlassian/callback", params={"code": "lead", "state": "forged"}
    )
    assert response.status_code == 400


def test_callback_rejects_state_without_cookie(client, atlassian):
    atlassian.add_user("lead", "acc-lead", "lead@example.com")
    login = client.get("/auth/atlassian/login", follow_redirects=False)
    state = login.headers["location"].split("state=")[1]
    client.cookies.clear()
    response = client.get(
        "/auth/atlassian/callback", params={"code": "lead", "state": state}
    )
    assert response.status_code == 400


def test_callback_reports_atlassian_denial(client):
    login = client.get("/auth/atlassian/login", follow_redirects=False)
    state = login.headers["location"].split("state=")[1]
    response = client.get(
        "/auth/atlassian/callback", params={"error": "access_denied", "state": state}
    )
    assert response.status_code == 400
    assert "access_denied" in response.json()["detail"]


def test_callback_with_bad_code_is_bad_gateway(client):
    login = client.get("/auth/atlassian/login", follow_redirects=False)
    state = login.headers["location"].split("state=")[1]
    response = client.get(
        "/auth/atlassian/callback", params={"code": "unknown", "state": state}
    )
    assert response.status_code == 502


def test_user_without_access_to_our_site_is_refused(client, atlassian):
    atlassian.resources = [{"id": "x", "url": "https://elsewhere.atlassian.net"}]
    atlassian.add_user("lead", "acc-lead", "lead@example.com")
    login = client.get("/auth/atlassian/login", follow_redirects=False)
    state = login.headers["location"].split("state=")[1]
    response = client.get(
        "/auth/atlassian/callback", params={"code": "lead", "state": state}
    )
    assert response.status_code == 403


def test_select_jira_site_without_base_url_takes_first():
    assert select_jira_site([{"id": "a", "url": "u"}], "") == "a"
    with pytest.raises(NoJiraSiteError):
        select_jira_site([], "")


@pytest.mark.parametrize("header", [None, "Bearer not-a-jwt", "Basic abc"])
def test_protected_endpoint_requires_valid_token(client, header):
    headers = {"Authorization": header} if header else {}
    assert client.get("/auth/me", headers=headers).status_code == 401


# --------------------------------------------------------------------------- #
# Jira access and token refresh
# --------------------------------------------------------------------------- #
def _service(session, cipher, atlassian) -> tuple[JiraAccessService, UserRepository]:
    users = UserRepository(session, cipher)
    return JiraAccessService(users, atlassian), users


def test_get_jira_access_returns_valid_token(client, atlassian, session, cipher):
    body = sign_in(client, atlassian, "lead", "acc-lead", "lead@example.com")
    service, users = _service(session, cipher, atlassian)
    token, cloud_id = service.get_jira_access(users.get(body["user"]["id"]))
    assert token.startswith("access-lead-")
    assert cloud_id == SITE_ID
    assert atlassian.refresh_calls == []


def test_get_jira_access_refreshes_expired_token(client, atlassian, session, cipher):
    body = sign_in(client, atlassian, "lead", "acc-lead", "lead@example.com")
    user_id = body["user"]["id"]
    old_refresh = UserRepository(session, cipher).get_tokens(user_id).refresh_token
    expire_tokens(session, user_id)

    service, users = _service(session, cipher, atlassian)
    token, _ = service.get_jira_access(users.get(user_id))

    assert atlassian.refresh_calls == [old_refresh]
    stored = users.get_tokens(user_id)
    assert stored.access_token == token
    assert stored.refresh_token != old_refresh  # rotated refresh token is kept
    assert stored.expires_at > datetime.now(timezone.utc)


def test_get_jira_access_when_refresh_is_revoked(client, atlassian, session, cipher):
    body = sign_in(client, atlassian, "lead", "acc-lead", "lead@example.com")
    expire_tokens(session, body["user"]["id"])
    atlassian.refresh_fails = True
    service, users = _service(session, cipher, atlassian)
    with pytest.raises(JiraAccessError):
        service.get_jira_access(users.get(body["user"]["id"]))


def test_get_jira_access_without_sign_in(session, cipher, atlassian):
    service, users = _service(session, cipher, atlassian)
    user = users.add(User(id=0, atlassian_account_id="acc-x", name="X"))
    with pytest.raises(JiraAccessError):
        service.get_jira_access(user)


# --------------------------------------------------------------------------- #
# Roles
# --------------------------------------------------------------------------- #
def test_admin_can_change_roles(client, admin_token, lead_token):
    lead_id = client.get("/auth/me", headers=auth_header(lead_token)).json()["id"]
    response = client.put(
        f"/users/{lead_id}/role",
        json={"role": "human_expert"},
        headers=auth_header(admin_token),
    )
    assert response.status_code == 200
    assert response.json()["role"] == "human_expert"
    # The role is read from the database, so it applies to the existing token.
    me = client.get("/auth/me", headers=auth_header(lead_token)).json()
    assert me["role"] == "human_expert"


def test_non_admin_cannot_change_roles(client, lead_token):
    response = client.put(
        "/users/1/role", json={"role": "admin"}, headers=auth_header(lead_token)
    )
    assert response.status_code == 403


def test_change_role_validation(client, admin_token):
    bad_role = client.put(
        "/users/1/role", json={"role": "king"}, headers=auth_header(admin_token)
    )
    missing = client.put(
        "/users/999/role", json={"role": "admin"}, headers=auth_header(admin_token)
    )
    assert bad_role.status_code == 422
    assert missing.status_code == 404


def test_only_admin_lists_users(client, admin_token, lead_token):
    assert client.get("/users", headers=auth_header(admin_token)).status_code == 200
    assert client.get("/users", headers=auth_header(lead_token)).status_code == 403


# --------------------------------------------------------------------------- #
# Config API
# --------------------------------------------------------------------------- #
VALID_CONFIG = {"threshold": 0.8, "pass_runs": 3, "max_reruns": 2, "max_heals_default": 4}


def test_get_config_needs_login(client, lead_token):
    assert client.get("/config").status_code == 401
    response = client.get("/config", headers=auth_header(lead_token))
    assert response.status_code == 200
    assert response.json() == DEFAULT_CONFIG.model_dump()


def test_admin_updates_config(client, admin_token):
    response = client.put("/config", json=VALID_CONFIG, headers=auth_header(admin_token))
    assert response.status_code == 200
    assert client.get("/config", headers=auth_header(admin_token)).json() == VALID_CONFIG


def test_non_admin_cannot_update_config(client, lead_token):
    response = client.put("/config", json=VALID_CONFIG, headers=auth_header(lead_token))
    assert response.status_code == 403


@pytest.mark.parametrize(
    "field, value",
    [
        ("threshold", -0.1),
        ("threshold", 1.5),
        ("pass_runs", 0),
        ("max_reruns", 0),
        ("max_heals_default", 0),
    ],
)
def test_invalid_config_is_rejected(client, admin_token, field, value):
    response = client.put(
        "/config", json=VALID_CONFIG | {field: value}, headers=auth_header(admin_token)
    )
    assert response.status_code == 422

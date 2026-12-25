"""Task 1 tests: app, repositories, Atlassian login, token refresh, roles, config."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from backend.schemas import DEFAULT_MODELS


import pytest

from backend.auth import (
    SESSION_COOKIE,
    STATE_COOKIE,
    JiraAccessError,
    JiraAccessService,
    NoJiraSiteError,
    UnknownJiraSiteError,
    select_jira_sites,
)
from backend.db import init_db
from backend.domain import Artifact, AtlassianTokens, Feedback, Role, User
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
from backend.schemas import Config, Failure, HealRules, RunResult, Story
from backend.settings import Settings, parse_site_list
from tests.conftest import (
    OTHER_SITE_ID,
    SITE_ID,
    SITE_URL,
    auth_header,
    expire_tokens,
    sign_in,
)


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


def test_story_repository_crud(db):
    repo = StoryRepository(db)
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


def test_story_repository_sync_is_per_user(db):
    repo = StoryRepository(db)
    repo.sync_for_user(1, "KAN", [_story(title="Old title"), _story("KAN-2")])
    repo.sync_for_user(2, "KAN", [_story(title="New title")])

    assert repo.get("KAN-1").title == "New title"  # refreshed, not duplicated
    assert len(repo.list()) == 2
    assert [s.key for s in repo.list_for_user(1)] == ["KAN-1", "KAN-2"]
    assert [s.key for s in repo.list_for_user(2)] == ["KAN-1"]
    assert repo.get_for_user("KAN-2", 2) is None
    assert repo.get_for_user("KAN-2", 1) is not None


def test_story_repository_resync_removes_stories_the_user_lost(db):
    repo = StoryRepository(db)
    repo.sync_for_user(1, "KAN", [_story(), _story("KAN-2")])
    repo.sync_for_user(1, "OTHER", [_story("OTHER-1")])
    repo.sync_for_user(1, "KAN", [_story()])  # KAN-2 no longer visible in Jira

    assert [s.key for s in repo.list_for_user(1)] == ["KAN-1", "OTHER-1"]
    assert repo.get("KAN-2") is not None  # kept for others / history


def test_story_repository_keeps_the_same_key_apart_per_site(db):
    repo = StoryRepository(db)
    repo.sync_for_user(1, "KAN", [_story(title="Team A")], site_id="site-a")
    repo.sync_for_user(2, "KAN", [_story(title="Team B")], site_id="site-b")

    assert repo.get("KAN-1", "site-a").title == "Team A"  # not overwritten
    assert repo.get("KAN-1", "site-b").title == "Team B"
    assert repo.get_for_user("KAN-1", 1).title == "Team A"
    assert repo.get_for_user("KAN-1", 1, "site-b") is None
    assert len(repo.list()) == 2
    assert [s.title for s in repo.list("site-b")] == ["Team B"]

    repo.sync_for_user(1, "KAN", [], site_id="site-b")  # other site: no effect on A
    assert repo.get_for_user("KAN-1", 1) is not None


def test_init_db_upgrades_stories_saved_before_sites(db):
    db["stories"].drop_indexes()
    db["stories"].create_index("key", unique=True)
    db["stories"].insert_one({"_id": "KAN-1", "key": "KAN-1", "title": "old"})

    init_db(db)

    assert db["stories"].count_documents({}) == 0  # re-imported on next sync
    assert not db["stories"].index_information()["key_1"].get("unique")
    repo = StoryRepository(db)
    repo.add(_story(), site_id="site-a")
    repo.add(_story(), site_id="site-b")  # same key, other site: allowed


def test_story_repository_add_makes_story_visible_to_importer(db):
    repo = StoryRepository(db)
    repo.add(_story(), imported_by=7)
    repo.add(_story("KAN-2"))
    assert [s.key for s in repo.list_for_user(7)] == ["KAN-1"]


def test_feedback_repository_crud(db):
    repo = FeedbackRepository(db)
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


def test_run_repository_crud(db):
    repo = RunRepository(db)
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


def test_artifact_repository_crud(db):
    repo = ArtifactRepository(db)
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


def test_config_repository_defaults_and_update(db):
    repo = ConfigRepository(db)
    assert repo.get() == DEFAULT_CONFIG
    new = Config(threshold=0.9, pass_runs=5, max_reruns=1, max_heals_default=2)
    assert repo.update(new) == new
    assert ConfigRepository(db).get() == new


def test_user_repository_crud_and_roles(db, cipher):
    repo = UserRepository(db, cipher)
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


def test_user_tokens_are_encrypted_at_rest(db, cipher):
    repo = UserRepository(db, cipher)
    user = repo.add(User(id=0, atlassian_account_id="acc-1", name="Zayd"))
    expires = datetime.now(timezone.utc) + timedelta(hours=1)
    repo.save_tokens(
        user.id,
        AtlassianTokens(access_token="plain-access", refresh_token="plain-refresh",
                        expires_at=expires),
    )

    doc = db["users"].find_one({"_id": user.id})
    assert "plain-access" not in doc["access_token_encrypted"]
    assert "plain-refresh" not in doc["refresh_token_encrypted"]

    tokens = repo.get_tokens(user.id)
    assert tokens.access_token == "plain-access"
    assert tokens.refresh_token == "plain-refresh"
    assert tokens.expires_at.tzinfo is not None


def test_user_without_tokens_returns_none(db, cipher):
    repo = UserRepository(db, cipher)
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
    assert body["user"]["jira_site_id"] == SITE_ID  # matched ALLOWED_JIRA_SITES
    assert [site["id"] for site in body["user"]["jira_sites"]] == [SITE_ID]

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


def _browser_sign_in(client, atlassian, code, account_id, email, next_path="/docs"):
    """Sign in like a person in a browser: login -> Atlassian -> back to the app."""
    atlassian.add_user(code, account_id, email)
    login = client.get(
        "/auth/atlassian/login", params={"next": next_path}, follow_redirects=False
    )
    state = login.headers["location"].split("state=")[1]
    return client.get(
        "/auth/atlassian/callback",
        params={"code": code, "state": state},
        follow_redirects=False,
    )


def test_browser_sign_in_returns_to_the_app_signed_in(client, atlassian):
    response = _browser_sign_in(client, atlassian, "lead", "acc-lead", "lead@example.com")
    assert response.status_code == 303
    assert response.headers["location"] == "/docs"
    assert SESSION_COOKIE in response.cookies

    me = client.get("/auth/me")  # no header: the session cookie identifies the user
    assert me.status_code == 200
    assert me.json()["atlassian_account_id"] == "acc-lead"


def test_each_browser_is_signed_in_as_its_own_user(atlassian):
    from fastapi.testclient import TestClient

    from backend.auth import get_atlassian_client
    from backend.main import app

    app.dependency_overrides[get_atlassian_client] = lambda: atlassian
    try:
        with TestClient(app) as alice, TestClient(app) as bob:
            _browser_sign_in(alice, atlassian, "alice", "acc-alice", "alice@example.com")
            _browser_sign_in(bob, atlassian, "bob", "acc-bob", "bob@example.com")
            assert alice.get("/auth/me").json()["email"] == "alice@example.com"
            assert bob.get("/auth/me").json()["email"] == "bob@example.com"
    finally:
        app.dependency_overrides.clear()


def test_logout_ends_the_browser_session(client, atlassian):
    _browser_sign_in(client, atlassian, "lead", "acc-lead", "lead@example.com")
    assert client.post("/auth/logout").status_code == 204
    assert client.get("/auth/me").status_code == 401


@pytest.mark.parametrize("next_path", ["https://evil.com", "//evil.com", "/\\evil.com", "docs"])
def test_login_refuses_open_redirects(client, next_path):
    response = client.get(
        "/auth/atlassian/login", params={"next": next_path}, follow_redirects=False
    )
    assert response.status_code == 400


RESOURCES = [
    {"id": "a", "url": "https://a.atlassian.net", "name": "A", "scopes": ["read:jira-work"]},
    {"id": "wiki", "url": "https://w.atlassian.net", "scopes": ["read:confluence-content"]},
    {"id": "b", "url": "https://B.atlassian.net/", "name": "B"},
]


def test_select_jira_sites_without_allowed_sites_takes_every_jira_site():
    sites = select_jira_sites(RESOURCES)
    assert [(s.id, s.url, s.name) for s in sites] == [
        ("a", "https://a.atlassian.net", "A"),
        ("b", "https://B.atlassian.net", "B"),  # the Confluence site is skipped
    ]
    with pytest.raises(NoJiraSiteError, match="no Jira site"):
        select_jira_sites([])


def test_select_jira_sites_with_allowed_sites():
    allowed = parse_site_list(" https://b.atlassian.net/ , ")
    assert allowed == ("https://b.atlassian.net",)
    assert [s.id for s in select_jira_sites(RESOURCES, allowed)] == ["b"]
    with pytest.raises(NoJiraSiteError, match="no access to https://c.atlassian.net"):
        select_jira_sites(RESOURCES, ("https://c.atlassian.net",))


def test_anyone_can_sign_in_when_no_sites_are_configured(client, atlassian, open_sign_in):
    atlassian.resources = [{"id": "solo", "url": "https://solo.atlassian.net"}]
    body = sign_in(client, atlassian, "guest", "acc-guest", "guest@gmail.com")
    assert body["user"]["role"] == "team_lead"
    assert body["user"]["jira_site_id"] == "solo"


def test_open_sign_in_keeps_all_sites_and_the_chosen_default(
    client, atlassian, open_sign_in
):
    body = sign_in(client, atlassian, "lead", "acc-lead", "lead@example.com")
    assert [s["id"] for s in body["user"]["jira_sites"]] == [OTHER_SITE_ID, SITE_ID]
    assert body["user"]["jira_site_id"] == OTHER_SITE_ID

    atlassian.resources = list(reversed(atlassian.resources))
    again = sign_in(client, atlassian, "lead", "acc-lead", "lead@example.com")
    assert again["user"]["jira_site_id"] == OTHER_SITE_ID  # default is kept

    atlassian.resources = [{"id": SITE_ID, "url": SITE_URL}]
    lost = sign_in(client, atlassian, "lead", "acc-lead", "lead@example.com")
    assert lost["user"]["jira_site_id"] == SITE_ID  # access to the old one is gone


@pytest.mark.parametrize("header", [None, "Bearer not-a-jwt", "Basic abc"])
def test_protected_endpoint_requires_valid_token(client, header):
    headers = {"Authorization": header} if header else {}
    assert client.get("/auth/me", headers=headers).status_code == 401


# --------------------------------------------------------------------------- #
# Jira access and token refresh
# --------------------------------------------------------------------------- #
def _service(db, cipher, atlassian) -> tuple[JiraAccessService, UserRepository]:
    users = UserRepository(db, cipher)
    return JiraAccessService(users, atlassian), users


def test_get_jira_access_returns_valid_token(client, atlassian, db, cipher):
    body = sign_in(client, atlassian, "lead", "acc-lead", "lead@example.com")
    service, users = _service(db, cipher, atlassian)
    token, cloud_id = service.get_jira_access(users.get(body["user"]["id"]))
    assert token.startswith("access-lead-")
    assert cloud_id == SITE_ID
    assert atlassian.refresh_calls == []


def test_get_jira_access_refreshes_expired_token(client, atlassian, db, cipher):
    body = sign_in(client, atlassian, "lead", "acc-lead", "lead@example.com")
    user_id = body["user"]["id"]
    old_refresh = UserRepository(db, cipher).get_tokens(user_id).refresh_token
    expire_tokens(db, user_id)

    service, users = _service(db, cipher, atlassian)
    token, _ = service.get_jira_access(users.get(user_id))

    assert atlassian.refresh_calls == [old_refresh]
    stored = users.get_tokens(user_id)
    assert stored.access_token == token
    assert stored.refresh_token != old_refresh  # rotated refresh token is kept
    assert stored.expires_at > datetime.now(timezone.utc)


def test_get_jira_access_when_refresh_is_revoked(client, atlassian, db, cipher):
    body = sign_in(client, atlassian, "lead", "acc-lead", "lead@example.com")
    expire_tokens(db, body["user"]["id"])
    atlassian.refresh_fails = True
    service, users = _service(db, cipher, atlassian)
    with pytest.raises(JiraAccessError):
        service.get_jira_access(users.get(body["user"]["id"]))


def test_get_jira_access_for_a_chosen_site(client, atlassian, db, cipher, open_sign_in):
    body = sign_in(client, atlassian, "lead", "acc-lead", "lead@example.com")
    service, users = _service(db, cipher, atlassian)
    user = users.get(body["user"]["id"])
    assert service.get_jira_access(user)[1] == OTHER_SITE_ID
    assert service.get_jira_access(user, SITE_ID)[1] == SITE_ID
    with pytest.raises(UnknownJiraSiteError):
        service.get_jira_access(user, "someone-elses-site")


def test_get_jira_access_without_sign_in(db, cipher, atlassian):
    service, users = _service(db, cipher, atlassian)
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
    assert client.get("/config", headers=auth_header(admin_token)).json() == {
        **VALID_CONFIG,
        "heal_rules": HealRules().model_dump(),
        "models": DEFAULT_MODELS,
    }


def test_settings_left_out_keep_their_saved_value(client, admin_token):
    headers = auth_header(admin_token)
    rules = {
        "by_points": [{"max_points": 2, "heals": 1}, {"max_points": 8, "heals": 5}],
        "large_stories": 6,
        "priority_caps": [{"priority": " Critical ", "heals": 1}],
    }
    assert client.put("/config", json={"heal_rules": rules}, headers=headers).status_code == 200
    saved = client.put("/config", json={"pass_runs": 7}, headers=headers).json()
    assert (saved["pass_runs"], saved["threshold"]) == (7, DEFAULT_CONFIG.threshold)
    assert saved["heal_rules"]["by_points"] == rules["by_points"]
    assert saved["heal_rules"]["priority_caps"] == [{"priority": "critical", "heals": 1}]


def test_settings_saved_before_the_heal_rules_still_load(db):
    db["config"].insert_one({"_id": "config", **VALID_CONFIG})
    assert ConfigRepository(db).get().heal_rules == HealRules()


@pytest.mark.parametrize(
    "rules",
    [
        {"by_points": [{"max_points": 3, "heals": 1}, {"max_points": 3, "heals": 2}]},
        {"by_points": [{"max_points": 0, "heals": 1}]},
        {"by_points": [{"max_points": 1, "heals": 0}]},
        {"large_stories": 0},
        {"priority_caps": [{"priority": "High", "heals": 1}, {"priority": "high", "heals": 2}]},
        {"priority_caps": [{"priority": "  ", "heals": 1}]},
        None,
    ],
)
def test_invalid_heal_rules_are_rejected(client, admin_token, rules):
    response = client.put(
        "/config", json={"heal_rules": rules}, headers=auth_header(admin_token)
    )
    assert response.status_code == 422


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


# --------------------------------------------------------------------------- #
# Clear errors instead of "Internal Server Error"
# --------------------------------------------------------------------------- #
def _http_client(handler):
    import httpx

    from backend.auth import HttpAtlassianClient
    from backend.settings import get_settings

    return HttpAtlassianClient(
        get_settings(), http=httpx.Client(transport=httpx.MockTransport(handler))
    )


@pytest.mark.parametrize("key", ["not-a-key", "abc=", " "])
def test_malformed_encryption_key_is_a_configuration_error(key):
    from backend.security import FernetTokenCipher
    from backend.settings import ConfigurationError

    with pytest.raises(ConfigurationError):
        FernetTokenCipher(key)


def test_malformed_encryption_key_returns_503_at_callback(client, atlassian):
    from backend.auth import get_token_cipher
    from backend.main import app
    from backend.security import FernetTokenCipher

    app.dependency_overrides[get_token_cipher] = lambda: FernetTokenCipher("broken")
    atlassian.add_user("lead", "acc-lead", "lead@example.com")
    login = client.get("/auth/atlassian/login", follow_redirects=False)
    state = login.headers["location"].split("state=")[1]
    response = client.get(
        "/auth/atlassian/callback", params={"code": "lead", "state": state}
    )
    assert response.status_code == 503
    assert "TOKEN_ENCRYPTION_KEY" in response.json()["detail"]


def test_atlassian_unreachable_is_an_atlassian_error():
    import httpx

    from backend.auth import AtlassianError

    def offline(request):
        raise httpx.ConnectError("no network", request=request)

    with pytest.raises(AtlassianError, match="Could not reach Atlassian"):
        _http_client(offline).exchange_code("code")


def test_token_error_includes_atlassians_reason():
    import httpx

    from backend.auth import AtlassianError

    def refuse(request):
        return httpx.Response(
            403, json={"error": "invalid_grant", "error_description": "Invalid code"}
        )

    with pytest.raises(AtlassianError, match="Invalid code"):
        _http_client(refuse).exchange_code("code")


def test_successful_token_and_profile_calls():
    import httpx

    def atlassian_api(request):
        if request.url.path == "/oauth/token":
            return httpx.Response(
                200, json={"access_token": "a", "refresh_token": "r", "expires_in": 60}
            )
        assert request.headers["Authorization"] == "Bearer a"
        return httpx.Response(200, json={"account_id": "acc-1"})

    client = _http_client(atlassian_api)
    grant = client.exchange_code("code")
    assert (grant.access_token, grant.refresh_token, grant.expires_in) == ("a", "r", 60)
    assert client.get_me("a") == {"account_id": "acc-1"}


def test_profile_without_account_id_is_reported(client, atlassian):
    atlassian.profiles["lead"] = {"email": "lead@example.com"}
    login = client.get("/auth/atlassian/login", follow_redirects=False)
    state = login.headers["location"].split("state=")[1]
    response = client.get(
        "/auth/atlassian/callback", params={"code": "lead", "state": state}
    )
    assert response.status_code == 502
    assert "read:me" in response.json()["detail"]


# --------------------------------------------------------------------------- #
# Deployment: the API and the app share one address on Vercel
# --------------------------------------------------------------------------- #
def test_the_front_end_address_defaults_to_the_vercel_site(monkeypatch):
    monkeypatch.setenv("FRONTEND_URL", "")
    monkeypatch.delenv("VERCEL_PROJECT_PRODUCTION_URL", raising=False)
    assert Settings.from_env().frontend_url == "http://localhost:5173"
    monkeypatch.setenv("VERCEL_PROJECT_PRODUCTION_URL", "our-site.vercel.app")
    assert Settings.from_env().frontend_url == "https://our-site.vercel.app"
    monkeypatch.setenv("FRONTEND_URL", "https://app.example.com/")
    assert Settings.from_env().frontend_url == "https://app.example.com"


# --------------------------------------------------------------------------- #
# Start-up
# --------------------------------------------------------------------------- #
def test_two_servers_can_drop_an_old_index_at_the_same_time():
    from pymongo.errors import OperationFailure

    from backend.db import _drop_obsolete_indexes

    class Collection:
        code = 27

        def index_information(self):
            return {"key_1": {"unique": True}, "story_key_1_run_number_1": {"unique": True}}

        def drop_index(self, name):
            raise OperationFailure("index not found", self.code)

    class Other(Collection):
        code = 13

    _drop_obsolete_indexes(dict.fromkeys(("stories", "runs"), Collection()))
    with pytest.raises(OperationFailure):
        _drop_obsolete_indexes(dict.fromkeys(("stories", "runs"), Other()))


def test_a_failed_start_never_shows_the_database_password(monkeypatch):
    from fastapi.testclient import TestClient
    from pymongo.errors import ServerSelectionTimeoutError

    import backend.main as main
    from backend.settings import ConfigurationError

    def fails():
        raise ServerSelectionTimeoutError("no answer")

    monkeypatch.setattr(main, "init_db", fails)
    with pytest.raises(ConfigurationError) as error:
        with TestClient(main.app):
            pass
    assert "mongodb" not in str(error.value)

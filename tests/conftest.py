"""Shared fixtures for the backend tests (Task 1).

The environment is set before ``backend`` is imported, so the app uses test
secrets. Every test gets an empty database: in-memory mongomock by default,
or a real server when TEST_MONGODB_URI is set. Atlassian is replaced by a
fake client: no test ever calls Atlassian or Jira.
"""

from __future__ import annotations

import dataclasses
import os
from datetime import datetime, timedelta, timezone

from cryptography.fernet import Fernet

os.environ.update(
    {
        "MODEL_C_URL": "",
        "MODEL_C_API_KEY": "",
        "MODEL_D_PATH": "",
        "MODEL_D_URL": "",
        "MODEL_D_API_KEY": "",
        "MONGODB_URI": "mongodb://localhost:27017",
        "MONGODB_DB": "jira_qa_agents_test",
        "ATLASSIAN_CLIENT_ID": "test-client-id",
        "ATLASSIAN_CLIENT_SECRET": "test-client-secret",
        "ALLOWED_JIRA_SITES": "https://our-team.atlassian.net",
        "ADMIN_EMAIL": "admin@example.com",
        "JWT_SECRET": "test-jwt-secret-that-is-long-enough-for-hs256",
        "TOKEN_ENCRYPTION_KEY": Fernet.generate_key().decode(),
    }
)

import mongomock  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from pymongo import MongoClient  # noqa: E402
from pymongo.database import Database  # noqa: E402

from backend import db as db_module  # noqa: E402
from backend.auth import (  # noqa: E402
    SESSION_COOKIE,
    AtlassianError,
    TokenGrant,
    get_atlassian_client,
)
from backend.db import get_database, init_db  # noqa: E402
from backend.main import app  # noqa: E402
from backend.security import FernetTokenCipher  # noqa: E402
from backend.settings import Settings, get_settings  # noqa: E402

SITE_ID = "cloud-123"
SITE_URL = "https://our-team.atlassian.net"
OTHER_SITE_ID = "other-site"


class FakeAtlassianClient:
    """Plays Atlassian's part: one user profile per authorization code."""

    def __init__(self) -> None:
        self.profiles: dict[str, dict] = {}
        self.resources: list[dict] = [
            {"id": OTHER_SITE_ID, "url": "https://elsewhere.atlassian.net"},
            {"id": SITE_ID, "url": SITE_URL},
        ]
        self.expires_in = 3600
        self.refresh_calls: list[str] = []
        self.refresh_fails = False
        self._issued = 0

    def add_user(self, code: str, account_id: str, email: str, name: str = "") -> None:
        self.profiles[code] = {
            "account_id": account_id,
            "email": email,
            "name": name or account_id,
        }

    def authorization_url(self, state: str) -> str:
        return f"https://auth.atlassian.com/authorize?state={state}"

    def _grant(self, owner: str) -> TokenGrant:
        self._issued += 1
        return TokenGrant(
            access_token=f"access-{owner}-{self._issued}",
            refresh_token=f"refresh-{owner}-{self._issued}",
            expires_in=self.expires_in,
        )

    def exchange_code(self, code: str) -> TokenGrant:
        if code not in self.profiles:
            raise AtlassianError("Invalid authorization code.")
        return self._grant(code)

    def refresh(self, refresh_token: str) -> TokenGrant:
        self.refresh_calls.append(refresh_token)
        if self.refresh_fails:
            raise AtlassianError("Refresh token revoked.")
        return self._grant(refresh_token.split("-")[1])

    def get_me(self, access_token: str) -> dict:
        return self.profiles[access_token.split("-")[1]]

    def get_accessible_resources(self, access_token: str) -> list[dict]:
        return self.resources


# Set TEST_MONGODB_URI (e.g. mongodb://localhost:27017) to run the same tests
# against a real MongoDB server; by default they use in-memory mongomock.
REAL_MONGODB_URI = os.environ.get("TEST_MONGODB_URI")


@pytest.fixture(autouse=True)
def fresh_database(monkeypatch):
    """Give every test an empty database."""
    if REAL_MONGODB_URI:
        client = MongoClient(REAL_MONGODB_URI, tz_aware=True)
    else:
        client = mongomock.MongoClient(tz_aware=True)
    monkeypatch.setattr(db_module, "get_client", lambda: client)
    client.drop_database(get_settings().mongodb_db)
    init_db()
    yield
    client.drop_database(get_settings().mongodb_db)
    client.close()


@pytest.fixture
def db() -> Database:
    return get_database()


@pytest.fixture
def cipher() -> FernetTokenCipher:
    return FernetTokenCipher(get_settings().token_encryption_key)


@pytest.fixture
def atlassian() -> FakeAtlassianClient:
    return FakeAtlassianClient()


@pytest.fixture
def client(atlassian: FakeAtlassianClient) -> TestClient:
    app.dependency_overrides[get_atlassian_client] = lambda: atlassian
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture
def open_sign_in(client: TestClient) -> Settings:
    """ALLOWED_JIRA_SITES empty: anyone with a Jira site may sign in."""
    settings = dataclasses.replace(get_settings(), allowed_jira_sites=())
    app.dependency_overrides[get_settings] = lambda: settings
    return settings


def sign_in(client: TestClient, atlassian: FakeAtlassianClient, code: str,
            account_id: str, email: str) -> dict:
    """Run the full OAuth round trip and return the callback's JSON body."""
    atlassian.add_user(code, account_id, email)
    login = client.get("/auth/atlassian/login", follow_redirects=False)
    assert login.status_code == 302
    state = login.headers["location"].split("state=")[1]
    response = client.get(
        "/auth/atlassian/callback", params={"code": code, "state": state}
    )
    assert response.status_code == 200, response.text
    # Behave like an API client: authenticate with the bearer token only.
    client.cookies.delete(SESSION_COOKIE)
    return response.json()


def auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def admin_token(client: TestClient, atlassian: FakeAtlassianClient) -> str:
    return sign_in(client, atlassian, "admin", "acc-admin", "admin@example.com")[
        "access_token"
    ]


@pytest.fixture
def lead_token(client: TestClient, atlassian: FakeAtlassianClient) -> str:
    return sign_in(client, atlassian, "lead", "acc-lead", "lead@example.com")[
        "access_token"
    ]


def expire_tokens(db: Database, user_id: int) -> None:
    """Move a user's stored token expiry into the past."""
    db["users"].update_one(
        {"_id": user_id},
        {"$set": {"token_expires_at": datetime.now(timezone.utc) - timedelta(minutes=5)}},
    )

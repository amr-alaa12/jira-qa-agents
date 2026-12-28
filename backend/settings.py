"""Application settings, read once from the environment (and ``.env``).

Every secret (OAuth client secret, JWT key, token encryption key) comes from
the environment only, never from code.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent

ATLASSIAN_SCOPES = (
    "read:jira-work",
    "read:jira-user",
    "read:me",
    "offline_access",
)
JIRA_WRITE_SCOPE = "write:jira-work"


def normalize_site_url(url: str) -> str:
    """Compare Jira sites by URL regardless of case or a trailing slash."""
    return url.strip().rstrip("/").lower()


def parse_site_list(value: str) -> tuple[str, ...]:
    """``"https://a.atlassian.net, https://b.atlassian.net"`` -> normalized URLs."""
    return tuple(normalize_site_url(part) for part in value.split(",") if part.strip())


class ConfigurationError(RuntimeError):
    """A required setting is missing from the environment / ``.env``."""


@dataclass(frozen=True)
class Settings:
    # MongoDB (open the same URI in MongoDB Compass to browse the data).
    mongodb_uri: str = "mongodb://localhost:27017"
    mongodb_db: str = "jira_qa_agents"

    atlassian_client_id: str = ""
    atlassian_client_secret: str = ""
    atlassian_redirect_uri: str = "http://localhost:8000/auth/atlassian/callback"
    atlassian_scopes: tuple[str, ...] = field(default=ATLASSIAN_SCOPES)

    # Jira sites whose members may sign in. Empty: any Atlassian user with a
    # Jira site can sign in and try the project with their own Jira.
    allowed_jira_sites: tuple[str, ...] = ()
    admin_email: str = ""

    jwt_secret: str = ""
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60 * 8

    token_encryption_key: str = ""

    # The React app: the login may send the browser back here.
    frontend_url: str = "http://localhost:5173"

    # Jira custom field with the acceptance criteria, e.g. customfield_10050.
    # Empty: they are read from the description.
    jira_ac_field: str = ""
    jira_story_points_field: str = ""

    # Remote Phi-4-mini Model C reviewer.
    model_c_url: str = ""
    model_c_api_key: str = field(default="", repr=False)

    # Optional local ModernBERT checkpoint, relative to the repository root.
    model_d_path: str = ""
    model_d_url: str = ""
    model_d_api_key: str = field(default="", repr=False)

    # The servers of Models A and B (ai_models/server.py). An address saved in
    # the app's Settings comes first (see pipeline.py).
    model_a_url: str = ""
    model_a_api_key: str = field(default="", repr=False)
    model_b_url: str = ""
    model_b_api_key: str = field(default="", repr=False)

    # Report every outcome as a comment in Jira. Needs write:jira-work in the
    # Atlassian developer console first: sign-in fails without it.
    jira_comments: bool = False

    @classmethod
    def from_env(cls) -> "Settings":
        load_dotenv(ROOT_DIR / ".env")
        env = os.environ
        defaults = cls()
        jira_comments = env.get("JIRA_COMMENTS", "").strip().lower() in ("1", "true", "yes", "on")
        return cls(
            mongodb_uri=env.get("MONGODB_URI", defaults.mongodb_uri),
            mongodb_db=env.get("MONGODB_DB", defaults.mongodb_db),
            atlassian_client_id=env.get("ATLASSIAN_CLIENT_ID", ""),
            atlassian_client_secret=env.get("ATLASSIAN_CLIENT_SECRET", ""),
            atlassian_redirect_uri=env.get(
                "ATLASSIAN_REDIRECT_URI", defaults.atlassian_redirect_uri
            ),
            allowed_jira_sites=parse_site_list(env.get("ALLOWED_JIRA_SITES", "")),
            admin_email=env.get("ADMIN_EMAIL", "").strip().lower(),
            jwt_secret=env.get("JWT_SECRET", ""),
            jwt_expire_minutes=int(
                env.get("JWT_EXPIRE_MINUTES", defaults.jwt_expire_minutes)
            ),
            token_encryption_key=env.get("TOKEN_ENCRYPTION_KEY", ""),
            frontend_url=(env.get("FRONTEND_URL", "").strip() or _default_frontend_url()).rstrip("/"),
            jira_ac_field=env.get("JIRA_AC_FIELD", "").strip(),
            jira_story_points_field=env.get("JIRA_STORY_POINTS_FIELD", "").strip(),
            model_c_url=env.get("MODEL_C_URL", "").strip().rstrip("/"),
            model_c_api_key=env.get("MODEL_C_API_KEY", "").strip(),
            model_d_url=env.get("MODEL_D_URL", "").strip().rstrip("/"),
            model_d_api_key=env.get("MODEL_D_API_KEY", "").strip(),
            model_d_path=env.get("MODEL_D_PATH", "").strip(),
            model_a_url=env.get("MODEL_A_URL", "").strip().rstrip("/"),
            model_a_api_key=env.get("MODEL_A_API_KEY", "").strip(),
            model_b_url=env.get("MODEL_B_URL", "").strip().rstrip("/"),
            model_b_api_key=env.get("MODEL_B_API_KEY", "").strip(),
            jira_comments=jira_comments,
            atlassian_scopes=(*ATLASSIAN_SCOPES, JIRA_WRITE_SCOPE)
            if jira_comments
            else ATLASSIAN_SCOPES,
        )


def _default_frontend_url() -> str:
    """On Vercel, the app and this API share one address (see vercel.json)."""
    host = os.environ.get("VERCEL_PROJECT_PRODUCTION_URL")
    return f"https://{host}" if host else Settings.frontend_url


@lru_cache
def get_settings() -> Settings:
    return Settings.from_env()

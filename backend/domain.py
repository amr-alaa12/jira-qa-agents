"""Backend-only data formats that ``schemas.py`` does not define.

Users, roles, feedback and artifacts are records owned by the backend
(Task 1). Repositories take and return these Pydantic models, never ORM rows.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from backend.schemas import Track


class Role(str, Enum):
    TEAM_LEAD = "team_lead"
    HUMAN_EXPERT = "human_expert"
    ADMIN = "admin"


ArtifactKind = Literal["tests", "code", "log", "report"]


class JiraSite(BaseModel):
    """A Jira Cloud site the user granted our app access to."""

    id: str  # Atlassian cloud ID
    url: str
    name: str = ""


class User(BaseModel):
    """A signed-in user. Atlassian tokens are never part of this model."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    atlassian_account_id: str
    name: str
    email: str | None = None
    role: Role = Role.TEAM_LEAD
    jira_site_id: str | None = None  # default site for syncing
    jira_sites: list[JiraSite] = Field(default_factory=list)


class AtlassianTokens(BaseModel):
    """Plain (decrypted) Atlassian tokens; only lives in memory."""

    access_token: str
    refresh_token: str | None = None
    expires_at: datetime


class Feedback(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int | None = None
    story_key: str
    source: str
    track: Track | None = None
    text: str
    created_at: datetime | None = None


class Artifact(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int | None = None
    story_key: str
    kind: ArtifactKind
    file_path: str
    created_at: datetime | None = None


class RoleUpdate(BaseModel):
    role: Role


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: User


class SyncRequest(BaseModel):
    project_key: str = Field(min_length=1, max_length=50)
    site_id: str | None = Field(
        default=None,
        description="One of your Jira sites (see GET /auth/me); default: your first site.",
    )


class SyncResponse(BaseModel):
    project_key: str
    site_id: str
    imported: int
    keys: list[str]

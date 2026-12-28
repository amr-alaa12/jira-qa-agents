"""Backend-only data formats that ``schemas.py`` does not define.

Users, roles, feedback and artifacts are records owned by the backend
(Task 1). Repositories take and return these Pydantic models, never ORM rows.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from backend.schemas import Decision, JiraComment, ModelName, Person, StoryStatus, Track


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
    site_id: str | None = None
    story_key: str
    source: str
    model: ModelName | None = None
    run_id: str | None = None
    track: Track | None = None
    text: str
    created_at: datetime | None = None


class Artifact(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int | None = None
    site_id: str | None = None
    story_key: str
    kind: ArtifactKind
    file_path: str  # empty when the server has no writable disk
    file_name: str = ""
    content: str | None = Field(default=None, repr=False)  # not loaded by ``list``
    created_at: datetime | None = None


class Draft(BaseModel):
    """One file written by a model for a story. Not run or reviewed yet."""

    id: int | None = None
    site_id: str
    story_key: str
    track: Track
    model: ModelName
    content: str
    interface_skeleton: str
    feedback: str = ""  # what this draft was asked to fix
    fixed_from: int | None = None  # the draft it corrects
    created_by_id: int
    created_at: datetime | None = None


class DraftRequest(BaseModel):
    """Write a new file, or fix ``fix_draft_id`` using ``feedback``."""

    track: Track
    interface_skeleton: str = Field(
        min_length=1,
        max_length=2000,
        description="Signatures in solution.py, e.g. def shipping_fee(weight_kg):",
    )
    fix_draft_id: int | None = None
    feedback: str = Field(default="", max_length=10_000)
    model: ModelName = Field(default="B", description="The model that writes it.")


Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class RunRequest(BaseModel):
    interface_skeleton: Text = Field(
        max_length=2000,
        description="Signatures in solution.py, e.g. def shipping_fee(weight_kg):",
    )


class RunSummary(BaseModel):
    """One line of a story's run history."""

    run_id: str
    status: StoryStatus
    started_by: Person | None
    heals_used: int
    max_heals: int
    decisions: list[Decision]
    escalation_reason: str | None
    jira_comment: JiraComment | None
    created_at: datetime
    updated_at: datetime


class Rejection(BaseModel):
    tracks: set[Track] = Field(min_length=1, description="What must be written again.")
    feedback: Text = Field(max_length=10_000)


class ArtifactInfo(BaseModel):
    """An artifact without its content."""

    id: int
    kind: ArtifactKind
    file_name: str
    created_at: datetime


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

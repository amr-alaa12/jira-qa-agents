"""Story API: import stories from the user's own Jira and read them back."""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pymongo.database import Database

from backend.auth import (
    CurrentUser,
    JiraAccessError,
    JiraAccessService,
    UnknownJiraSiteError,
    get_jira_access_service,
    resolve_site_id,
)
from backend.db import get_database
from backend.domain import SyncRequest, SyncResponse, User
from backend.repositories import StoryRepository
from backend.schemas import Story

router = APIRouter(prefix="/stories", tags=["stories"])

# fetch_stories(project_key, access_token, cloud_id) -> list[Story]
StoryFetcher = Callable[[str, str, str], list[Story]]


def fake_fetch_stories(project_key: str, access_token: str, cloud_id: str) -> list[Story]:
    """Stand-in for Task 3's connector until backend/jira_connector.py exists."""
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


def get_story_fetcher() -> StoryFetcher:
    """Use Task 3's real connector when present, otherwise the fake."""
    try:
        from backend.jira_connector import fetch_stories
    except ImportError:
        return fake_fetch_stories
    return fetch_stories


def get_story_repository(
    db: Annotated[Database, Depends(get_database)],
) -> StoryRepository:
    return StoryRepository(db)


StoryRepoDep = Annotated[StoryRepository, Depends(get_story_repository)]
SiteQuery = Annotated[
    str | None,
    Query(description="One of your Jira site ids (see GET /auth/me); default: all / default."),
]


def _checked_site(user: User, site_id: str | None) -> str | None:
    """Reject a site the user did not grant us (400) before touching data."""
    if site_id is None:
        return None
    try:
        return resolve_site_id(user, site_id)
    except UnknownJiraSiteError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from None


@router.post("/sync", response_model=SyncResponse, summary="Import stories from my Jira")
def sync_stories(
    body: SyncRequest,
    user: CurrentUser,
    repo: StoryRepoDep,
    access: Annotated[JiraAccessService, Depends(get_jira_access_service)],
    fetch: Annotated[StoryFetcher, Depends(get_story_fetcher)],
) -> SyncResponse:
    _checked_site(user, body.site_id)
    try:
        access_token, cloud_id = access.get_jira_access(user, body.site_id)
    except JiraAccessError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, str(exc)) from None

    try:
        stories = fetch(body.project_key, access_token, cloud_id)
    except Exception as exc:  # connector failures must not leak as 500s
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, f"Could not read stories from Jira: {exc}"
        ) from None

    repo.sync_for_user(user.id, body.project_key, stories, site_id=cloud_id)
    return SyncResponse(
        project_key=body.project_key,
        site_id=cloud_id,
        imported=len(stories),
        keys=[story.key for story in stories],
    )


@router.get("", response_model=list[Story], summary="Stories from my own Jira")
def list_stories(
    user: CurrentUser, repo: StoryRepoDep, site_id: SiteQuery = None
) -> list[Story]:
    return repo.list_for_user(user.id, _checked_site(user, site_id))


@router.get("/{key}", response_model=Story, summary="One of my stories by its Jira key")
def read_story(
    key: str, user: CurrentUser, repo: StoryRepoDep, site_id: SiteQuery = None
) -> Story:
    # Stories the user's Jira did not return are reported as not found.
    story = repo.get_for_user(key, user.id, _checked_site(user, site_id))
    if story is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Story {key} not found.")
    return story

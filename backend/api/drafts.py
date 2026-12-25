"""Drafts API: Model B writes or fixes the code and tests of a story.

Drafts are saved in MongoDB. They are not run or reviewed: that is the job of
the Designer once the Sandbox, Reviewer and Triage are connected.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pymongo.database import Database

from backend.api.stories import SiteQuery, StoryRepoDep, checked_site
from backend.auth import CurrentUser, SettingsDep
from backend.db import get_database
from backend.designer import AgentError, Generator, build_brief
from backend.domain import Draft, DraftRequest, Feedback, User
from backend.model_b_generator import ModelBGenerator
from backend.model_gateway import ModelGateway, model_b_provider
from backend.repositories import DraftRepository, StoryRepository
from backend.schemas import Story
from backend.settings import ConfigurationError

router = APIRouter(prefix="/stories/{key}/drafts", tags=["drafts"])


def get_generator(settings: SettingsDep) -> Generator:
    if not settings.model_b_url:
        raise ConfigurationError("MODEL_B_URL is missing. Start the Model B server first.")
    gateway = ModelGateway()
    gateway.register("B", model_b_provider(settings.model_b_url))
    return ModelBGenerator(gateway)


def get_draft_repository(db: Annotated[Database, Depends(get_database)]) -> DraftRepository:
    return DraftRepository(db)


DraftRepoDep = Annotated[DraftRepository, Depends(get_draft_repository)]


def _my_story(
    key: str, user: User, stories: StoryRepository, site_id: str | None
) -> tuple[Story, str]:
    """The story and its site, or 404 if the user's Jira did not return it."""
    site = stories.site_for_user(key, user.id, checked_site(user, site_id))
    story = stories.get_for_user(key, user.id, site) if site else None
    if story is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Story {key} not found.")
    return story, site


@router.get("", response_model=list[Draft], summary="Drafts of a story, newest first")
def list_drafts(
    key: str,
    user: CurrentUser,
    stories: StoryRepoDep,
    drafts: DraftRepoDep,
    site_id: SiteQuery = None,
) -> list[Draft]:
    _, site = _my_story(key, user, stories, site_id)
    return drafts.list(site, key)


@router.post(
    "",
    response_model=Draft,
    status_code=status.HTTP_201_CREATED,
    summary="Write or fix the code or tests with Model B",
)
def create_draft(
    key: str,
    body: DraftRequest,
    user: CurrentUser,
    stories: StoryRepoDep,
    drafts: DraftRepoDep,
    generator: Annotated[Generator, Depends(get_generator)],
    site_id: SiteQuery = None,
) -> Draft:
    story, site = _my_story(key, user, stories, site_id)
    if not any(criterion.strip() for criterion in story.acceptance_criteria):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"{key} has no acceptance criteria. Add them in Jira and sync again.",
        )

    previous = ""
    feedback = body.feedback.strip()
    if body.fix_draft_id is not None:
        old = drafts.get(body.fix_draft_id)
        if old is None or (old.site_id, old.story_key, old.track) != (site, key, body.track):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Draft to fix not found.")
        if not feedback:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Say what to fix in `feedback`.")
        previous = old.content
    elif feedback:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "`feedback` needs `fix_draft_id`.")

    history = (
        [Feedback(story_key=key, source="user", track=body.track, text=feedback)]
        if feedback
        else []
    )
    brief = build_brief(
        story, body.track, history, body.interface_skeleton, previous_output=previous
    )
    try:
        output = generator.generate(brief, "B")
    except AgentError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Model B failed: {exc}") from None
    return drafts.add(
        Draft(
            site_id=site,
            story_key=key,
            track=output.track,
            model=output.model,
            content=output.content,
            interface_skeleton=body.interface_skeleton,
            feedback=feedback,
            fixed_from=body.fix_draft_id,
            created_by_id=user.id,
        )
    )

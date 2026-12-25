"""Drafts API: Model B writes or fixes the code and tests of a story.

Drafts are saved in MongoDB. They are not run or reviewed: that is the job of
the Designer once the Sandbox, Reviewer and Triage are connected.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import computed_field
from pymongo.database import Database

from backend.api.stories import SiteQuery, StoryRepoDep, my_story
from backend.auth import CurrentUser
from backend.db import get_database
from backend.designer import (
    AgentError,
    Generator,
    MissingCriteriaError,
    build_brief,
    require_criteria,
)
from backend.domain import Draft, DraftRequest, Feedback
from backend.pipeline import ConnectedSettings, model_b_generator
from backend.repositories import DraftRepository
from backend.settings import ConfigurationError

router = APIRouter(prefix="/stories/{key}/drafts", tags=["drafts"])


class DraftAnswer(Draft):
    @computed_field(description="False if the file may have been cut off.")
    @property
    def is_valid_python(self) -> bool:
        try:
            compile(self.content, "draft", "exec")
        except (SyntaxError, ValueError):
            return False
        return True


def get_generator(settings: ConnectedSettings) -> Generator:
    generator = model_b_generator(settings)
    if generator is None:
        raise ConfigurationError(
            "Model B is not connected. An administrator can connect it in Settings "
            "(or set MODEL_B_URL)."
        )
    return generator


def get_draft_repository(db: Annotated[Database, Depends(get_database)]) -> DraftRepository:
    return DraftRepository(db)


DraftRepoDep = Annotated[DraftRepository, Depends(get_draft_repository)]


@router.get("", response_model=list[DraftAnswer], summary="Drafts of a story, newest first")
def list_drafts(
    key: str,
    user: CurrentUser,
    stories: StoryRepoDep,
    drafts: DraftRepoDep,
    site_id: SiteQuery = None,
) -> list[Draft]:
    _, site = my_story(key, user, stories, site_id)
    return drafts.list(site, key)


@router.post(
    "",
    response_model=DraftAnswer,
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
    story, site = my_story(key, user, stories, site_id)
    try:
        require_criteria(story)
    except MissingCriteriaError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None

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

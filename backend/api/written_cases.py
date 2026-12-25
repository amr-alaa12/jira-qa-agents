"""Test cases API: the prototype's generator, which needs no language model."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from backend.api.stories import SiteQuery, StoryRepoDep, my_story
from backend.auth import CurrentUser
from backend.designer import MissingCriteriaError, require_criteria
from prototype.generator.core import generate_test_cases
from prototype.model.predict import predict_category

router = APIRouter(prefix="/stories/{key}/test-cases", tags=["test cases"])


class WrittenTestCase(BaseModel):
    """A test case for people to read, not a pytest file."""

    id: str
    title: str
    type: str = Field(description="The predicted category of its acceptance criterion.")
    input: str
    steps: list[str]
    expected: str


@router.post("", response_model=list[WrittenTestCase], summary="Write test cases from templates")
def create_test_cases(
    key: str, user: CurrentUser, stories: StoryRepoDep, site_id: SiteQuery = None
) -> list[dict[str, Any]]:
    """Nothing is saved: the same story always gives the same test cases."""
    story, _ = my_story(key, user, stories, site_id)
    try:
        require_criteria(story)
    except MissingCriteriaError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    categories = [predict_category(text) for text in story.acceptance_criteria]
    return generate_test_cases(story.model_dump(), categories)

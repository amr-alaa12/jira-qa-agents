"""HTTP implementation of the Designer's Reviewer protocol.

Only the current candidate and original requirements go to the worker;
the Designer still selects the best candidate and owns the score threshold.
"""
from __future__ import annotations

import re
from typing import Literal
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, Field

from ai_models.prompts import requirement
from backend.designer import AgentError
from backend.schemas import GeneratedOutput, Score, Story

_NUMBERED = re.compile(r"^AC\s*\d+\s*[:.)-]", re.I)


def review_requirement(story: Story, interface_skeleton: str = "") -> str:
    # Match the writer's requirements format, without generation/healing feedback.
    lines = [story.description.strip() or story.title.strip()]
    for n, criterion in enumerate(story.acceptance_criteria, 1):
        criterion = criterion.strip()
        if criterion:
            lines.append(criterion if _NUMBERED.match(criterion) else f"AC{n}: {criterion}")
    return requirement("\n".join(filter(None, lines)), interface_skeleton.strip())


class Prediction(BaseModel):
    score: float = Field(strict=True, ge=0, le=1, allow_inf_nan=False)
    verdict: Literal["met", "partial", "not met"]
    probabilities: tuple[float, float, float]
    note: str = ""


class RemoteReviewer:
    def __init__(self, url: str, key: str):
        self._endpoint = url.rstrip("/") + "/v1/review"
        self._key = key

    def score(self, story: Story, candidate: GeneratedOutput, *,
              interface_skeleton: str = "") -> Score:
        if candidate.story_key != story.key:
            raise AgentError("Candidate belongs to another story.")
        try:
            response = httpx.post(
                self._endpoint,
                headers={"Authorization": f"Bearer {self._key}"},
                json={
                    "track": {"code": "CODE", "tests": "TEST"}[candidate.track],
                    "requirement": review_requirement(story, interface_skeleton),
                    "artifact": candidate.content,
                },
                timeout=90, follow_redirects=False,
            )
            response.raise_for_status()
            prediction = Prediction.model_validate_json(response.content)
            p = prediction.probabilities
            # The worker rounds each probability independently to three places.
            if (not all(0 <= value <= 1 for value in p)
                    or abs(sum(p) - 1) > .002
                    or abs(prediction.score - (p[2] + .5 * p[1])) > .002):
                raise ValueError("Inconsistent Model C probabilities.")
        except (httpx.HTTPError, ValueError):
            raise AgentError(
                "Model C unavailable or invalid response. Check the worker, URL and API key."
            ) from None
        # The original model does not generate an explanation. Don't fabricate one.
        feedback = prediction.note or (
            f"Model C verdict: {prediction.verdict}. "
            "Check the candidate against the original acceptance criteria."
        )
        return Score(story_key=story.key, track=candidate.track, model=candidate.model,
                     version=candidate.version, score=prediction.score, feedback=feedback)


def model_c(url: str, key: str) -> RemoteReviewer | None:
    if not url or not key or len(key) < 32 or not key.isascii() or not key.isprintable():
        return None
    try:
        parsed = urlsplit(url)
        local = parsed.hostname in {"localhost", "127.0.0.1", "::1"}
        if (not parsed.hostname or parsed.username is not None or parsed.password is not None
                or parsed.query or parsed.fragment or parsed.path not in ("", "/")
                or not (parsed.scheme == "https" or (local and parsed.scheme == "http"))):
            return None
        _ = parsed.port  # catch malformed ports
    except ValueError:
        return None
    return RemoteReviewer(url, key)

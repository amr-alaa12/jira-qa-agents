"""Writes the tests or the code of a story with our trained Model B.

Implements the Designer's ``Generator`` for both tracks, for Model B only. The
prompts come from ``ai_models/prompts.py``: the model only works well with the
text it was trained on, so do not reword it here.
"""

from __future__ import annotations

import re

from ai_models.prompts import code_prompt, extract, heal_prompt, requirement, tests_prompt
from backend.designer import AgentError
from backend.model_gateway import ModelGateway
from backend.schemas import Brief, GeneratedOutput, ModelName, ModelRequest

MAX_TOKENS = 900  # the longest answer in training
_PROMPT_TRACK = {"tests": "TEST", "code": "CODE"}
_NUMBERED = re.compile(r"^AC\s*\d+\s*[:.)-]", re.I)


class ModelBGenerator:
    def __init__(self, gateway: ModelGateway) -> None:
        self._gateway = gateway

    def generate(self, brief: Brief, model: ModelName) -> GeneratedOutput:
        if model != "B":
            raise AgentError("this generator only runs Model B.")
        request = ModelRequest(
            model_name=model, prompt=build_prompt(brief), max_tokens=MAX_TOKENS
        )
        try:
            response = self._gateway.generate(request)
        except (KeyError, RuntimeError) as exc:
            raise AgentError(str(exc)) from exc
        content = extract(response.text)
        if not content:
            raise AgentError("the output is empty.")
        return GeneratedOutput(
            story_key=brief.story_key, track=brief.track, model=model, content=content
        )


def build_prompt(brief: Brief) -> str:
    story = requirement(_story_text(brief), brief.interface_skeleton.strip())
    if brief.previous_output and brief.feedback:
        track = _PROMPT_TRACK[brief.track]
        return heal_prompt(story, track, brief.previous_output, brief.feedback[-1])
    return (tests_prompt if brief.track == "tests" else code_prompt)(story)


def _story_text(brief: Brief) -> str:
    """The user story, then one ``AC1: ...`` line per criterion, as in training."""
    lines = [brief.story_description.strip() or brief.story_title.strip()]
    for number, criterion in enumerate(brief.acceptance_criteria, start=1):
        lines.append(criterion if _NUMBERED.match(criterion) else f"AC{number}: {criterion}")
    return "\n".join(line for line in lines if line)

"""Shared data formats (owner: Amr, Task 2).

PROVISIONAL STAND-IN written by Task 1 so the backend can be built and tested
before Amr pushes the real file. The fields follow the "Shared data formats"
table in the Round 1 plan exactly. When Amr's version lands, his file replaces
this one as-is; the backend only relies on the documented fields.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Track = Literal["tests", "code"]
ModelName = Literal["A", "B"]
TriageCategory = Literal["test_case_issue", "code_bug", "flaky", "environment"]


class Story(BaseModel):
    key: str
    title: str
    description: str = ""
    acceptance_criteria: list[str] = Field(default_factory=list)
    priority: str | None = None
    story_points: float | None = None
    status: str | None = None


class Brief(BaseModel):
    story_key: str
    track: Track
    acceptance_criteria: list[str] = Field(default_factory=list)
    interface_skeleton: str = ""
    feedback: list[str] = Field(default_factory=list)


class GeneratedOutput(BaseModel):
    story_key: str
    track: Track
    model: ModelName
    content: str


class Score(BaseModel):
    story_key: str
    track: Track
    model: ModelName
    score: float = Field(ge=0, le=1)
    feedback: str = ""


class ModelRequest(BaseModel):
    model_name: str
    prompt: str
    max_tokens: int = 1024


class ModelResponse(BaseModel):
    model_name: str
    text: str
    tokens_in: int = 0
    tokens_out: int = 0
    seconds: float = 0.0
    cost: float = 0.0


class Failure(BaseModel):
    test_name: str
    message: str = ""
    traceback: str = ""


class RunResult(BaseModel):
    story_key: str
    run_number: int
    passed: bool
    failures: list[Failure] = Field(default_factory=list)
    environment_error: bool = False
    log_path: str | None = None


class TriageResult(BaseModel):
    failure: Failure
    category: TriageCategory
    reason: str = ""


class HealDecision(BaseModel):
    heal: bool
    heals_used: int
    max_heals: int
    track_to_rebrief: Track | None = None
    escalate: bool = False


class Config(BaseModel):
    threshold: float
    pass_runs: int
    max_reruns: int
    max_heals_default: int


class EvidenceReport(BaseModel):
    story_key: str
    tests: str
    code: str
    scores: list[Score] = Field(default_factory=list)
    run_results: list[RunResult] = Field(default_factory=list)
    triage_results: list[TriageResult] = Field(default_factory=list)
    heals_used: int = 0


class Scenario(BaseModel):
    case_id: str
    story: Story
    max_heals: int
    pass_runs: int
    threshold: float
    injected_scenario: str
    expected_triage_category: TriageCategory | None = None
    expected_healed_track: Track | None = None
    expected_final_status: str

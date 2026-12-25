"""Shared data formats (owner: Amr, Task 2).

Every part of the system sends and receives data in these formats, so the
parts fit together. To change one, ask Amr.

Track independence: a tests brief never contains code and a code brief never
contains tests. ``Brief`` has no field for the other track's output
(``previous_output`` is the track's own last file), and
``backend/designer.py`` cleans the feedback before it goes into a brief.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

Track = Literal["tests", "code"]
ModelName = Literal["A", "B"]
TriageCategory = Literal["test_case_issue", "code_bug", "flaky", "environment"]
StoryStatus = Literal[
    "generating",
    "reviewing",
    "running",
    "healing",
    "awaiting_approval",
    "escalated",
    "passed",
]


class Story(BaseModel):
    """A Jira user story."""

    key: str
    title: str
    description: str = ""
    acceptance_criteria: list[str] = Field(default_factory=list)
    priority: str | None = None
    story_points: float | None = None
    status: str | None = None  # the status in Jira, not our pipeline status


class Brief(BaseModel):
    """What the Designer gives a generator, for one track only."""

    story_key: str
    track: Track
    story_title: str = ""
    story_description: str = ""
    acceptance_criteria: list[str] = Field(default_factory=list)
    interface_skeleton: str = ""
    feedback: list[str] = Field(default_factory=list)  # oldest first
    previous_output: str = ""  # this track's own file to fix; empty: write a new one


class GeneratedOutput(BaseModel):
    """One candidate: the test file or the code file written by one model."""

    story_key: str
    track: Track
    model: ModelName
    content: str


class Score(BaseModel):
    """The Reviewer's (Model C) score of one candidate."""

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
    """One failed test in one run."""

    test_name: str
    message: str = ""
    traceback: str = ""


class RunResult(BaseModel):
    """One run of the selected tests against the selected code."""

    story_key: str
    run_number: int
    passed: bool
    failures: list[Failure] = Field(default_factory=list)
    environment_error: bool = False
    log_path: str | None = None


class TriageResult(BaseModel):
    """Triage's (Model D) classification of one failure.

    ``culprit_track`` is needed for ``flaky``, where either track can be the
    unstable one. For the other categories the category already decides it.
    """

    failure: Failure
    category: TriageCategory
    reason: str = ""
    culprit_track: Track | None = None


class HealDecision(BaseModel):
    """Heal Control's answer: heal one track, or escalate to a human.

    ``heals_used`` includes the heal that this decision allows.
    """

    heal: bool
    heals_used: int
    max_heals: int
    track_to_rebrief: Track | None = None
    escalate: bool = False


class Config(BaseModel):
    """Pipeline settings (Config API)."""

    threshold: float
    pass_runs: int
    max_reruns: int
    max_heals_default: int


class EvidenceReport(BaseModel):
    """What the human expert reads before approving."""

    story_key: str
    tests: str
    code: str
    scores: list[Score] = Field(default_factory=list)
    run_results: list[RunResult] = Field(default_factory=list)
    triage_results: list[TriageResult] = Field(default_factory=list)
    heals_used: int = 0


class StoryRun(BaseModel):
    """The state of one verification of one story, saved after every step."""

    run_id: str
    story_key: str
    status: StoryStatus = "generating"
    status_history: list[StoryStatus] = Field(default_factory=list)
    heals_used: int = 0
    max_heals: int
    reruns_used: int = 0
    healed_tracks: list[Track] = Field(default_factory=list)
    tests: GeneratedOutput | None = None  # T*
    code: GeneratedOutput | None = None  # C*
    scores: list[Score] = Field(default_factory=list)
    run_results: list[RunResult] = Field(default_factory=list)
    triage_results: list[TriageResult] = Field(default_factory=list)
    escalation_reason: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class Scenario(BaseModel):
    """One row of the scenarios dataset."""

    case_id: str
    story: Story
    max_heals: int
    pass_runs: int
    threshold: float
    injected_scenario: str
    expected_triage_category: TriageCategory | None = None
    expected_healed_track: Track | None = None
    expected_final_status: str

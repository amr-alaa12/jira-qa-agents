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

from pydantic import BaseModel, Field, field_validator, model_validator

from backend.models import utcnow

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
    "taken_over",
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
    version: int = Field(default=1, ge=1)


class Score(BaseModel):
    """The Reviewer's (Model C) score of one candidate."""

    story_key: str
    track: Track
    model: ModelName
    version: int = Field(default=1, ge=1)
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
    confidence: float | None = Field(default=None, ge=0, le=1)
    provisional: bool = False
    needs_human: bool = False

    @model_validator(mode="after")
    def flag_weak_evidence(self):
        self.provisional = (
            self.provisional or self.confidence is None or self.confidence < 0.5
        )
        return self


class HealDecision(BaseModel):
    """Heal Control's answer: heal one track, or escalate to a human.

    ``heals_used`` includes the heal that this decision allows.
    """

    heal: bool
    heals_used: int
    max_heals: int
    track_to_rebrief: Track | None = None
    escalate: bool = False


class HealStep(BaseModel):
    """Stories of up to ``max_points`` story points get ``heals`` heals."""

    max_points: float = Field(gt=0)
    heals: int = Field(ge=1)


class PriorityCap(BaseModel):
    """Stories with this Jira priority get at most ``heals`` heals."""

    priority: str = Field(min_length=1, max_length=50)
    heals: int = Field(ge=1)

    @field_validator("priority", mode="before")
    @classmethod
    def _normalize(cls, value: object) -> object:
        return value.strip().lower() if isinstance(value, str) else value


class HealRules(BaseModel):
    """How many heals a story gets: the smaller of a base and a cap.

    Base, from the size: a bigger story has more places to go wrong, so it gets
    more attempts. Cap, from the priority: the more critical the story, the
    sooner a human should see it. Priorities that are not listed have no cap.

    The defaults give the expected max_heals for 17 of the 18 cases in the
    scenarios dataset. The exception is TC-017, which has the same priority and
    points as TC-009 but a lower limit (see tests/test_heal_control.py).
    """

    by_points: list[HealStep] = Field(
        default_factory=lambda: [
            HealStep(max_points=1, heals=1),
            HealStep(max_points=3, heals=2),
            HealStep(max_points=5, heals=3),
        ],
        max_length=20,
    )
    large_stories: int = Field(default=4, ge=1, description="More points than the last step.")
    priority_caps: list[PriorityCap] = Field(
        default_factory=lambda: [
            PriorityCap(priority="highest", heals=2),
            PriorityCap(priority="high", heals=3),
        ],
        max_length=20,
    )

    @field_validator("by_points")
    @classmethod
    def _points_rise(cls, steps: list[HealStep]) -> list[HealStep]:
        points = [step.max_points for step in steps]
        if any(low >= high for low, high in zip(points, points[1:])):
            raise ValueError("Each size step needs more story points than the one before it.")
        return steps

    @field_validator("priority_caps")
    @classmethod
    def _one_cap_each(cls, caps: list[PriorityCap]) -> list[PriorityCap]:
        if len({cap.priority for cap in caps}) != len(caps):
            raise ValueError("Each priority can have only one cap.")
        return caps
DEFAULT_MODELS: dict[str, str] = {
    "model_a": "Qwen2.5-Coder-7B-Instruct",
    "model_b": "granite-4.2-3b",
    "reviewer": "Phi-4-mini-instruct",
    "triage": "ModernBERT-base",
}


class Config(BaseModel):
    """Pipeline settings (Config API)."""

    threshold: float
    pass_runs: int
    max_reruns: int
    max_heals_default: int
    heal_rules: HealRules = Field(default_factory=HealRules)
    models: dict[str, str] = Field(default_factory=lambda: dict(DEFAULT_MODELS))



class EvidenceReport(BaseModel):
    """What the human expert reads before approving."""

    story_key: str
    tests: str
    code: str
    scores: list[Score] = Field(default_factory=list)
    run_results: list[RunResult] = Field(default_factory=list)
    triage_results: list[TriageResult] = Field(default_factory=list)
    heals_used: int = 0


class Person(BaseModel):
    """Who did something, with their name at that time."""

    id: int
    name: str


class Decision(BaseModel):
    """What a human expert decided about a run."""

    action: Literal["approved", "rejected", "taken_over"]
    expert: Person | None = None
    tracks: list[Track] = Field(default_factory=list)  # rejected: what to write again
    feedback: str = ""  # rejected: why
    at: datetime


class TriageSummary(BaseModel):
    test_name: str
    category: TriageCategory
    reason: str = ""


class Attempt(BaseModel):
    """One round of a run: the first one, or the one after a heal."""

    number: int
    tracks: list[Track]  # written in this round
    scores: list[Score] = Field(default_factory=list)
    run_numbers: list[int] = Field(default_factory=list)  # see StoryRun.run_results
    triage: list[TriageSummary] = Field(default_factory=list)
    feedback: dict[Track, str] = Field(default_factory=dict)  # why it was not enough


class JiraComment(BaseModel):
    """The comment that reports the outcome of a run in Jira."""

    status: Literal["posting", "posted", "failed"]
    error: str = ""
    at: datetime


class StageEvent(BaseModel):
    timestamp: datetime = Field(default_factory=utcnow)
    stage: Literal[
        "generation",
        "status",
        "score",
        "selection",
        "classification",
        "heal",
        "approval",
        "rerun",
        "execution",
        "feedback",
    ]
    track: Track | None = None
    model: ModelName | None = None
    version: int | None = None
    detail: str
    run_number: int | None = None


class StoryRun(BaseModel):
    """The state of one verification of one story, saved after every step."""

    run_id: str
    site_id: str | None = None  # the Jira site; None: started by a script
    story_key: str
    interface_skeleton: str = ""
    started_by: Person | None = None
    status: StoryStatus = "generating"
    candidates: list[GeneratedOutput] = Field(default_factory=list)
    events: list[StageEvent] = Field(default_factory=list)
    story_snapshot: Story | None = None
    config_snapshot: Config | None = None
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
    attempts: list[Attempt] = Field(default_factory=list)
    escalation_reason: str | None = None
    decisions: list[Decision] = Field(default_factory=list)
    artifact_ids: list[int] = Field(default_factory=list)
    jira_comment: JiraComment | None = None
    version: int = 0  # counts the saves, so that two people cannot overwrite each other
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

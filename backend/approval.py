"""What a human expert decides about a finished run.

These steps only need the saved run. Rejecting also starts a heal, so the main
part of it is in ``designer.py``.
"""

from __future__ import annotations

from backend.models import utcnow
from backend.repositories import NotFoundError
from backend.schemas import Decision, Person, StageEvent, StoryRun, StoryStatus, Track
from backend.story_runs import StoryRunRepository


class WrongStatusError(ValueError):
    """The run is not in the status that this decision needs."""


def approve(runs: StoryRunRepository, run_id: str, expert: Person | None = None) -> StoryRun:
    """The expert accepts the evidence: the story is verified."""
    run = require_status(runs, run_id, "awaiting_approval")
    run.decisions.append(Decision(action="approved", expert=expert, at=utcnow()))
    run.events.append(StageEvent(stage="approval", detail="approved"))
    return runs.set_status(run, "passed")


def take_over(runs: StoryRunRepository, run_id: str, expert: Person) -> StoryRun:
    """The expert finishes an escalated story by hand."""
    run = require_status(runs, run_id, "escalated")
    run.decisions.append(Decision(action="taken_over", expert=expert, at=utcnow()))
    return runs.set_status(run, "taken_over")


def reject_decision(expert: Person, tracks: list[Track], feedback: str) -> Decision:
    return Decision(
        action="rejected", expert=expert, tracks=tracks, feedback=feedback, at=utcnow()
    )


def require_status(runs: StoryRunRepository, run_id: str, status: StoryStatus) -> StoryRun:
    run = runs.get(run_id)
    if run is None:
        raise NotFoundError(f"Run {run_id} not found.")
    if run.status != status:
        raise WrongStatusError(
            f"This needs a run that is {_words(status)}, but it is {_words(run.status)}."
        )
    return run


def _words(status: StoryStatus) -> str:
    return status.replace("_", " ")

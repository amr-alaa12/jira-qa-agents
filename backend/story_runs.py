"""Saves the state of each verification run: status, heals used and results.

The Designer saves after every step, so the status and the heals used are not
lost if the server stops (NFR10). One document per run, in its own collection.
"""

from __future__ import annotations

from pymongo import DESCENDING
from pymongo.database import Database

from backend.models import utcnow
from backend.schemas import StoryRun

STORY_RUNS = "story_runs"


class StoryRunRepository:
    def __init__(self, db: Database) -> None:
        self._collection = db[STORY_RUNS]

    def save(self, run: StoryRun) -> StoryRun:
        """Insert the run, or replace its saved state."""
        now = utcnow()
        run = run.model_copy(update={"created_at": run.created_at or now, "updated_at": now})
        self._collection.replace_one(
            {"_id": run.run_id}, {"_id": run.run_id, **run.model_dump()}, upsert=True
        )
        return run

    def get(self, run_id: str) -> StoryRun | None:
        doc = self._collection.find_one({"_id": run_id})
        return StoryRun.model_validate(doc) if doc else None

    def list(self, story_key: str) -> list[StoryRun]:
        """Every run of a story, newest first."""
        docs = self._collection.find({"story_key": story_key}).sort("created_at", DESCENDING)
        return [StoryRun.model_validate(doc) for doc in docs]

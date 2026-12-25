"""Saves the state of each verification run: status, heals used and results.

The Designer saves after every step, so the status and the heals used are not
lost if the server stops (NFR10). One document per run, in its own collection.
"""

from __future__ import annotations

from datetime import timedelta

from pymongo import DESCENDING
from pymongo.database import Database
from pymongo.errors import DuplicateKeyError

from backend.models import STORY_RUNS, utcnow
from backend.schemas import JiraComment, StoryRun, StoryStatus

IN_PROGRESS: tuple[StoryStatus, ...] = ("generating", "reviewing", "running", "healing")
STALE_AFTER = timedelta(minutes=60)
_COMMENT_TIMEOUT = timedelta(minutes=5)


class RunChangedError(Exception):
    """Someone else changed the run after it was read."""

    def __init__(self) -> None:
        super().__init__("This run has just changed. Refresh it and look again.")


class ActiveRunError(Exception):
    """The story already has a run that is not finished."""


class StoryRunRepository:
    def __init__(self, db: Database) -> None:
        self._collection = db[STORY_RUNS]

    def save(self, run: StoryRun) -> StoryRun:
        """Insert a new run, or update it if nobody else did since it was read.

        ``jira_comment`` is only written by the two comment methods below.
        """
        now = utcnow()
        saved = run.model_copy(
            update={
                "created_at": run.created_at or now,
                "updated_at": now,
                "version": run.version + 1,
            }
        )
        active_key = _active_key(saved)
        active = {"active_key": active_key} if active_key else {}
        if run.version == 0:
            try:
                self._collection.insert_one({"_id": run.run_id, **saved.model_dump(), **active})
            except DuplicateKeyError:
                raise ActiveRunError(
                    f"{run.story_key} already has a run that is in progress or waiting for approval."
                ) from None
            return saved
        change = {"$set": saved.model_dump(exclude={"jira_comment"}) | active}
        if not active:
            change["$unset"] = {"active_key": ""}
        result = self._collection.update_one({"_id": run.run_id, "version": run.version}, change)
        if result.matched_count == 0:
            raise RunChangedError
        return saved

    def set_status(self, run: StoryRun, status: StoryStatus) -> StoryRun:
        """Change the status of ``run`` itself and save it."""
        run.status = status
        run.status_history.append(status)
        saved = self.save(run)
        run.created_at, run.updated_at = saved.created_at, saved.updated_at
        run.version = saved.version
        return run

    def get(self, run_id: str) -> StoryRun | None:
        doc = self._collection.find_one({"_id": run_id})
        return StoryRun.model_validate(doc) if doc else None

    def list(self, story_key: str, site_id: str | None = None) -> list[StoryRun]:
        """Every run of a story, newest first. ``site_id=None``: any site."""
        query = {"story_key": story_key} | ({} if site_id is None else {"site_id": site_id})
        docs = self._collection.find(query).sort("created_at", DESCENDING)
        return [StoryRun.model_validate(doc) for doc in docs]

    def escalate_if_stale(self, run: StoryRun) -> bool:
        """Hand over a run whose server stopped in the middle of it."""
        if run.status not in IN_PROGRESS or run.updated_at > utcnow() - STALE_AFTER:
            return False
        run.escalation_reason = "The server stopped during this run."
        self.set_status(run, "escalated")
        return True

    # -- the Jira comment --------------------------------------------------- #
    def claim_comment(self, run_id: str) -> bool:
        """Reserve the comment, so that it is posted once. False: already taken."""
        now = utcnow()
        result = self._collection.update_one(
            {
                "_id": run_id,
                "$or": [
                    {"jira_comment": None},
                    {"jira_comment.status": "failed"},
                    # The server stopped while posting.
                    {
                        "jira_comment.status": "posting",
                        "jira_comment.at": {"$lt": now - _COMMENT_TIMEOUT},
                    },
                ],
            },
            {"$set": {"jira_comment": JiraComment(status="posting", at=now).model_dump()}},
        )
        return result.matched_count == 1

    def finish_comment(self, run_id: str, error: str = "") -> None:
        comment = JiraComment(status="failed" if error else "posted", error=error, at=utcnow())
        self._collection.update_one(
            {"_id": run_id}, {"$set": {"jira_comment": comment.model_dump()}}
        )


def _active_key(run: StoryRun) -> str | None:
    """Set while a run blocks a new one. Runs started by scripts never do."""
    if run.site_id is None or run.status not in (*IN_PROGRESS, "awaiting_approval"):
        return None
    return f"{run.site_id}/{run.story_key}"

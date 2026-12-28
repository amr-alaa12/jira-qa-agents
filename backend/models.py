"""MongoDB collections, their document shapes and their indexes.

Only the repositories read or write these collections. Document shapes:

users      {_id: int, atlassian_account_id, name, email, role, jira_site_id,
            jira_sites: [{id, url, name}],
            access_token_encrypted, refresh_token_encrypted, token_expires_at,
            created_at, updated_at}
stories    {_id: ObjectId, site_id: <Jira cloud ID>, key, project_key, title, description,
            acceptance_criteria: [str], priority, story_points, status,
            visible_to: [user id], imported_by_id, imported_at}
feedback   {_id: int, site_id, story_key, source, track, text, created_at}
runs       {_id: ObjectId, site_id, story_key, run_number, passed, environment_error,
            failures: [{test_name, message, traceback}], log_path, created_at}
artifacts  {_id: int, site_id, story_key, kind, file_path, file_name, content, created_at}
drafts     {_id: int, site_id, story_key, track, model, content, interface_skeleton,
            feedback, fixed_from, created_by_id, created_at}
story_runs {_id: run_id, site_id, story_key, status, active_key, version, ...}
            (see story_runs.py)
config     {_id: "config", threshold, pass_runs, max_reruns, max_heals_default, heal_rules}
connections {_id: "model_a" or "model_b", url, api_key_encrypted}
counters   {_id: <collection name>, seq: int}   (auto-increment integer ids)
"""

from __future__ import annotations

from datetime import datetime, timezone

from pymongo import ASCENDING, IndexModel

USERS = "users"
STORIES = "stories"
FEEDBACK = "feedback"
RUNS = "runs"
ARTIFACTS = "artifacts"
DRAFTS = "drafts"
STORY_RUNS = "story_runs"
CONFIG = "config"
CONNECTIONS = "connections"
COUNTERS = "counters"

INDEXES: dict[str, list[IndexModel]] = {
    USERS: [
        IndexModel([("atlassian_account_id", ASCENDING)], unique=True),
        IndexModel([("email", ASCENDING)]),
    ],
    STORIES: [
        IndexModel([("site_id", ASCENDING), ("key", ASCENDING)], unique=True),
        IndexModel([("key", ASCENDING)]),
        IndexModel([("visible_to", ASCENDING)]),
        IndexModel([("project_key", ASCENDING)]),
    ],
    FEEDBACK: [IndexModel([("story_key", ASCENDING), ("_id", ASCENDING)])],
    RUNS: [
        IndexModel(
            [("site_id", ASCENDING), ("story_key", ASCENDING), ("run_number", ASCENDING)],
            unique=True,
        )
    ],
    STORY_RUNS: [
        IndexModel([("site_id", ASCENDING), ("story_key", ASCENDING)]),
        # Only unfinished runs have an active_key: one at a time per story.
        IndexModel([("active_key", ASCENDING)], unique=True, sparse=True),
    ],
    ARTIFACTS: [IndexModel([("story_key", ASCENDING), ("kind", ASCENDING)])],
    DRAFTS: [IndexModel([("site_id", ASCENDING), ("story_key", ASCENDING)])],
}

# Indexes from earlier versions, dropped at start-up.
OBSOLETE_INDEXES: dict[str, list[str]] = {
    STORIES: ["key_1"],  # stories were unique by key before they were per site
    RUNS: ["story_key_1_run_number_1"],  # the same for sandbox runs
}


def utcnow() -> datetime:
    return datetime.now(timezone.utc)

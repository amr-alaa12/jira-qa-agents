"""MongoDB connection, index set-up and the FastAPI database dependency.

Browse the data with MongoDB Compass by connecting to ``MONGODB_URI``
(default ``mongodb://localhost:27017``) and opening the ``MONGODB_DB``
database (default ``jira_qa_agents``).
"""

from __future__ import annotations

from functools import lru_cache

from pymongo import MongoClient, ReturnDocument
from pymongo.database import Database
from pymongo.errors import OperationFailure

from backend.models import COUNTERS, INDEXES, OBSOLETE_INDEXES, STORIES
from backend.settings import get_settings


_INDEX_NOT_FOUND = 27  # MongoDB's error code


@lru_cache
def get_client() -> MongoClient:
    """One shared client per process (it holds its own connection pool).

    ``tz_aware`` makes every datetime come back as UTC-aware.
    """
    settings = get_settings()
    return MongoClient(settings.mongodb_uri, tz_aware=True, serverSelectionTimeoutMS=5000)


def get_database() -> Database:
    """FastAPI dependency: the application database."""
    return get_client()[get_settings().mongodb_db]


def init_db(db: Database | None = None) -> None:
    """Create the collections' indexes and upgrade older data (idempotent)."""
    db = get_database() if db is None else db
    _drop_obsolete_indexes(db)
    # Stories saved before they were stored per Jira site; the next
    # POST /stories/sync imports them again.
    db[STORIES].delete_many({"site_id": {"$exists": False}})
    for collection, indexes in INDEXES.items():
        db[collection].create_indexes(indexes)


def _drop_obsolete_indexes(db: Database) -> None:
    for collection, names in OBSOLETE_INDEXES.items():
        existing = db[collection].index_information()
        for name in names:
            if name in existing and existing[name].get("unique"):
                try:
                    db[collection].drop_index(name)
                except OperationFailure as exc:
                    # Another copy of the server started at the same time and was faster.
                    if exc.code != _INDEX_NOT_FOUND:
                        raise


def next_id(db: Database, collection: str) -> int:
    """Atomic auto-increment integer id for ``collection``."""
    counter = db[COUNTERS].find_one_and_update(
        {"_id": collection},
        {"$inc": {"seq": 1}},
        upsert=True,
        return_document=ReturnDocument.AFTER,
    )
    return int(counter["seq"])

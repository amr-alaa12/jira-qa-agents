"""MongoDB connection, index set-up and the FastAPI database dependency.

Browse the data with MongoDB Compass by connecting to ``MONGODB_URI``
(default ``mongodb://localhost:27017``) and opening the ``MONGODB_DB``
database (default ``jira_qa_agents``).
"""

from __future__ import annotations

from functools import lru_cache

from pymongo import MongoClient, ReturnDocument
from pymongo.database import Database

from backend.models import COUNTERS, INDEXES
from backend.settings import get_settings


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
    """Create the collections' indexes (idempotent)."""
    db = get_database() if db is None else db
    for collection, indexes in INDEXES.items():
        db[collection].create_indexes(indexes)


def next_id(db: Database, collection: str) -> int:
    """Atomic auto-increment integer id for ``collection``."""
    counter = db[COUNTERS].find_one_and_update(
        {"_id": collection},
        {"$inc": {"seq": 1}},
        upsert=True,
        return_document=ReturnDocument.AFTER,
    )
    return int(counter["seq"])

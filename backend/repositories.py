"""Repositories: one class per MongoDB collection.

Each repository hides PyMongo behind ``add / get / list / update`` methods
that take and return Pydantic models (``schemas.py`` or ``domain.py``), so the
rest of the system never touches raw documents or queries.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from pymongo import ASCENDING, DESCENDING, ReturnDocument
from pymongo.database import Database

from backend.db import next_id
from backend.domain import Artifact, AtlassianTokens, Draft, Feedback, Role, User
from backend.models import (
    ARTIFACTS,
    CONFIG,
    CONNECTIONS,
    DRAFTS,
    FEEDBACK,
    RUNS,
    STORIES,
    USERS,
    utcnow,
)
from backend.schemas import Config, ModelName, RunResult, Story
from backend.security import TokenCipher

DEFAULT_CONFIG = Config(threshold=0.8, pass_runs=3, max_reruns=3, max_heals_default=3)

Document = dict[str, Any]


class NotFoundError(LookupError):
    """Raised when an ``update`` targets a document that does not exist."""


def _as_utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _with_id(doc: Document) -> Document:
    """Expose Mongo's ``_id`` as the model's ``id``."""
    return {**doc, "id": doc["_id"]}


def _story_query(story_key: str, site_id: str | None) -> Document:
    """``site_id=None`` means "any site"."""
    return {"story_key": story_key} | ({} if site_id is None else {"site_id": site_id})


class _Repository:
    collection_name: str

    def __init__(self, db: Database) -> None:
        self._db = db
        self._collection = db[self.collection_name]

    def _update_one(self, query: Document, fields: Document, error: str) -> Document:
        doc = self._collection.find_one_and_update(
            query, {"$set": fields}, return_document=ReturnDocument.AFTER
        )
        if doc is None:
            raise NotFoundError(error)
        return doc


class StoryRepository(_Repository):
    """Stories, per Jira site, plus which users may see each one.

    A story is identified by its Jira site (cloud ID) and key, because two
    teams' sites can both have a ``KAN-1``. ``visible_to`` holds the ids of
    the users whose own Jira returned the story, so every user only ever sees
    stories they can open in Jira. ``get`` / ``list`` are for system code
    (the Designer); API endpoints use ``get_for_user`` / ``list_for_user``.
    ``site_id=None`` on a lookup means "any site".
    """

    collection_name = STORIES
    _FIELDS = (
        "title",
        "description",
        "acceptance_criteria",
        "priority",
        "story_points",
        "status",
    )

    @classmethod
    def _fields(cls, story: Story) -> Document:
        return story.model_dump(include=set(cls._FIELDS))

    @staticmethod
    def _to_schema(doc: Document) -> Story:
        return Story.model_validate(doc)

    @staticmethod
    def _query(key: str, site_id: str | None) -> Document:
        return {"key": key} if site_id is None else {"key": key, "site_id": site_id}

    def _find(self, query: Document) -> list[Story]:
        docs = self._collection.find(query).sort([("key", ASCENDING), ("site_id", ASCENDING)])
        return [self._to_schema(doc) for doc in docs]

    def add(
        self, story: Story, imported_by: int | None = None, site_id: str | None = None
    ) -> Story:
        doc = {
            "site_id": site_id,
            "key": story.key,
            **self._fields(story),
            "visible_to": [] if imported_by is None else [imported_by],
            "imported_by_id": imported_by,
            "imported_at": utcnow(),
        }
        self._collection.insert_one(doc)
        return self._to_schema(doc)

    def get(self, key: str, site_id: str | None = None) -> Story | None:
        doc = self._collection.find_one(self._query(key, site_id))
        return self._to_schema(doc) if doc else None

    def list(self, site_id: str | None = None) -> list[Story]:
        return self._find({} if site_id is None else {"site_id": site_id})

    def get_for_user(
        self, key: str, user_id: int, site_id: str | None = None
    ) -> Story | None:
        doc = self._collection.find_one({**self._query(key, site_id), "visible_to": user_id})
        return self._to_schema(doc) if doc else None

    def site_for_user(self, key: str, user_id: int, site_id: str | None = None) -> str | None:
        """The Jira site of the story that ``get_for_user`` returns."""
        doc = self._collection.find_one({**self._query(key, site_id), "visible_to": user_id})
        return doc["site_id"] if doc else None

    def list_for_user(self, user_id: int, site_id: str | None = None) -> list[Story]:
        query: Document = {"visible_to": user_id}
        if site_id is not None:
            query["site_id"] = site_id
        return self._find(query)

    def update(self, story: Story, site_id: str | None = None) -> Story:
        doc = self._update_one(
            self._query(story.key, site_id), self._fields(story), f"Story {story.key} not found."
        )
        return self._to_schema(doc)

    def sync_for_user(
        self,
        user_id: int,
        project_key: str,
        stories: list[Story],
        site_id: str | None = None,
    ) -> None:
        """Save what ``user_id``'s own Jira site returned for ``project_key``.

        New stories are inserted, existing ones refreshed, the user is added
        to each story's ``visible_to``, and removed from the project's stories
        their Jira no longer returns (deleted, moved, or access revoked).
        """
        now = utcnow()
        for story in stories:
            self._collection.update_one(
                {"site_id": site_id, "key": story.key},
                {
                    "$set": {
                        "project_key": project_key,
                        **self._fields(story),
                        "imported_by_id": user_id,
                        "imported_at": now,
                    },
                    "$addToSet": {"visible_to": user_id},
                },
                upsert=True,
            )
        self._collection.update_many(
            {
                "site_id": site_id,
                "project_key": project_key,
                "key": {"$nin": [story.key for story in stories]},
                "visible_to": user_id,
            },
            {"$pull": {"visible_to": user_id}},
        )


class FeedbackRepository(_Repository):
    collection_name = FEEDBACK

    def add(self, feedback: Feedback) -> Feedback:
        doc = {
            "_id": next_id(self._db, FEEDBACK),
            **feedback.model_dump(exclude={"id", "created_at"}),
            "created_at": utcnow(),
        }
        self._collection.insert_one(doc)
        return Feedback.model_validate(_with_id(doc))

    def get(self, feedback_id: int) -> Feedback | None:
        doc = self._collection.find_one({"_id": feedback_id})
        return Feedback.model_validate(_with_id(doc)) if doc else None

    def list(
        self, story_key: str, track: str | None = None, site_id: str | None = None
    ) -> list[Feedback]:
        """Feedback history of a story, oldest first, optionally per track."""
        query = _story_query(story_key, site_id)
        if track is not None:
            query["track"] = track
        docs = self._collection.find(query).sort("_id", ASCENDING)
        return [Feedback.model_validate(_with_id(doc)) for doc in docs]

    def update(self, feedback: Feedback) -> Feedback:
        doc = self._update_one(
            {"_id": feedback.id},
            {"source": feedback.source, "track": feedback.track, "text": feedback.text},
            f"Feedback {feedback.id} not found.",
        )
        return Feedback.model_validate(_with_id(doc))


class RunRepository(_Repository):
    collection_name = RUNS

    @staticmethod
    def _fields(result: RunResult) -> Document:
        return result.model_dump(include={"passed", "environment_error", "failures", "log_path"})

    @staticmethod
    def _to_schema(doc: Document) -> RunResult:
        return RunResult.model_validate(doc)

    def add(self, result: RunResult, site_id: str | None = None) -> RunResult:
        doc = {
            "site_id": site_id,
            "story_key": result.story_key,
            "run_number": result.run_number,
            **self._fields(result),
            "created_at": utcnow(),
        }
        self._collection.insert_one(doc)
        return self._to_schema(doc)

    def get(self, story_key: str, run_number: int) -> RunResult | None:
        doc = self._collection.find_one({"story_key": story_key, "run_number": run_number})
        return self._to_schema(doc) if doc else None

    def list(self, story_key: str, site_id: str | None = None) -> list[RunResult]:
        docs = self._collection.find(_story_query(story_key, site_id)).sort(
            "run_number", ASCENDING
        )
        return [self._to_schema(doc) for doc in docs]

    def update(self, result: RunResult) -> RunResult:
        doc = self._update_one(
            {"story_key": result.story_key, "run_number": result.run_number},
            self._fields(result),
            f"Run {result.run_number} of {result.story_key} not found.",
        )
        return self._to_schema(doc)


class ArtifactRepository(_Repository):
    collection_name = ARTIFACTS

    def add(self, artifact: Artifact) -> Artifact:
        doc = {
            "_id": next_id(self._db, ARTIFACTS),
            **artifact.model_dump(exclude={"id", "created_at"}),
            "created_at": utcnow(),
        }
        self._collection.insert_one(doc)
        return Artifact.model_validate(_with_id(doc))

    def get(self, artifact_id: int) -> Artifact | None:
        doc = self._collection.find_one({"_id": artifact_id})
        return Artifact.model_validate(_with_id(doc)) if doc else None

    def list(self, story_key: str, kind: str | None = None) -> list[Artifact]:
        """Oldest first, without the content of the files."""
        query: Document = {"story_key": story_key}
        if kind is not None:
            query["kind"] = kind
        return self._find(query)

    def list_by_ids(self, artifact_ids: list[int]) -> list[Artifact]:
        return self._find({"_id": {"$in": artifact_ids}})

    def _find(self, query: Document) -> list[Artifact]:
        docs = self._collection.find(query, {"content": 0}).sort("_id", ASCENDING)
        return [Artifact.model_validate(_with_id(doc)) for doc in docs]

    def update(self, artifact: Artifact) -> Artifact:
        doc = self._update_one(
            {"_id": artifact.id},
            {"kind": artifact.kind, "file_path": artifact.file_path},
            f"Artifact {artifact.id} not found.",
        )
        return Artifact.model_validate(_with_id(doc))


class DraftRepository(_Repository):
    """Files written by a model, kept per Jira site and story."""

    collection_name = DRAFTS

    def add(self, draft: Draft) -> Draft:
        doc = {
            "_id": next_id(self._db, DRAFTS),
            **draft.model_dump(exclude={"id", "created_at"}),
            "created_at": utcnow(),
        }
        self._collection.insert_one(doc)
        return Draft.model_validate(_with_id(doc))

    def get(self, draft_id: int) -> Draft | None:
        doc = self._collection.find_one({"_id": draft_id})
        return Draft.model_validate(_with_id(doc)) if doc else None

    def list(self, site_id: str, story_key: str) -> list[Draft]:
        """Newest first."""
        docs = self._collection.find({"site_id": site_id, "story_key": story_key}).sort(
            "_id", DESCENDING
        )
        return [Draft.model_validate(_with_id(doc)) for doc in docs]


class UserRepository(_Repository):
    """Users and their Atlassian tokens, which are encrypted before storage."""

    collection_name = USERS

    def __init__(self, db: Database, cipher: TokenCipher | None = None) -> None:
        super().__init__(db)
        self._cipher = cipher

    @property
    def _required_cipher(self) -> TokenCipher:
        if self._cipher is None:
            raise RuntimeError("A TokenCipher is required to read or write tokens.")
        return self._cipher

    @staticmethod
    def _to_schema(doc: Document) -> User:
        return User.model_validate(_with_id(doc))

    def _set(self, user_id: int, fields: Document) -> Document:
        return self._update_one(
            {"_id": user_id}, {**fields, "updated_at": utcnow()}, f"User {user_id} not found."
        )

    def add(self, user: User) -> User:
        now = utcnow()
        doc = {
            "_id": next_id(self._db, USERS),
            **user.model_dump(exclude={"id"}, mode="json"),
            "created_at": now,
            "updated_at": now,
        }
        self._collection.insert_one(doc)
        return self._to_schema(doc)

    def get(self, user_id: int) -> User | None:
        doc = self._collection.find_one({"_id": user_id})
        return self._to_schema(doc) if doc else None

    def get_by_account_id(self, account_id: str) -> User | None:
        doc = self._collection.find_one({"atlassian_account_id": account_id})
        return self._to_schema(doc) if doc else None

    def list(self) -> list[User]:
        return [self._to_schema(doc) for doc in self._collection.find().sort("_id", ASCENDING)]

    def update(self, user: User) -> User:
        fields = user.model_dump(
            include={"name", "email", "role", "jira_site_id", "jira_sites"}, mode="json"
        )
        return self._to_schema(self._set(user.id, fields))

    def set_role(self, user_id: int, role: Role) -> User:
        return self._to_schema(self._set(user_id, {"role": role.value}))

    def save_tokens(self, user_id: int, tokens: AtlassianTokens) -> None:
        cipher = self._required_cipher
        fields: Document = {
            "access_token_encrypted": cipher.encrypt(tokens.access_token),
            "token_expires_at": tokens.expires_at,
        }
        if tokens.refresh_token:
            fields["refresh_token_encrypted"] = cipher.encrypt(tokens.refresh_token)
        self._set(user_id, fields)

    def get_tokens(self, user_id: int) -> AtlassianTokens | None:
        doc = self._collection.find_one({"_id": user_id})
        if doc is None:
            raise NotFoundError(f"User {user_id} not found.")
        access = doc.get("access_token_encrypted")
        expires_at = doc.get("token_expires_at")
        if not access or expires_at is None:
            return None
        cipher = self._required_cipher
        refresh = doc.get("refresh_token_encrypted")
        return AtlassianTokens(
            access_token=cipher.decrypt(access),
            refresh_token=cipher.decrypt(refresh) if refresh else None,
            expires_at=_as_utc(expires_at),
        )


class ConfigRepository(_Repository):
    """The single config document; created with defaults on first read."""

    collection_name = CONFIG
    _DOC_ID = "config"

    def get(self) -> Config:
        doc = self._collection.find_one_and_update(
            {"_id": self._DOC_ID},
            {"$setOnInsert": DEFAULT_CONFIG.model_dump()},
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
        return Config.model_validate(doc)

    def update(self, config: Config) -> Config:
        doc = self._collection.find_one_and_update(
            {"_id": self._DOC_ID},
            {"$set": config.model_dump()},
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
        return Config.model_validate(doc)


class ModelConnectionRepository(_Repository):
    """Where Model A or B runs, if an administrator saved it. The key is encrypted."""

    collection_name = CONNECTIONS

    def __init__(self, db: Database, cipher: TokenCipher, model: ModelName) -> None:
        super().__init__(db)
        self._cipher = cipher
        self._doc_id = f"model_{model.lower()}"

    def exists(self) -> bool:
        return self._collection.count_documents({"_id": self._doc_id}, limit=1) > 0

    def get(self) -> tuple[str, str] | None:
        """The address and the key. None if the key was encrypted with an older secret."""
        doc = self._collection.find_one({"_id": self._doc_id})
        if doc is None:
            return None
        try:
            return doc["url"], self._cipher.decrypt(doc["api_key_encrypted"])
        except RuntimeError:
            return None

    def save(self, url: str, api_key: str) -> None:
        doc = {"url": url, "api_key_encrypted": self._cipher.encrypt(api_key)}
        self._collection.replace_one({"_id": self._doc_id}, doc, upsert=True)

    def delete(self) -> None:
        self._collection.delete_one({"_id": self._doc_id})

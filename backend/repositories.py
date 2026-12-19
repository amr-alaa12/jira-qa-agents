"""Repositories: one class per table.

Each repository hides SQLAlchemy behind ``add / get / list / update`` methods
that take and return Pydantic models (``schemas.py`` or ``domain.py``), so the
rest of the system never touches ORM rows or SQL.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.domain import Artifact, AtlassianTokens, Feedback, Role, User
from backend.models import (
    ArtifactModel,
    ConfigModel,
    FeedbackModel,
    RunModel,
    StoryModel,
    UserModel,
)
from backend.schemas import Config, Failure, RunResult, Story
from backend.security import TokenCipher

DEFAULT_CONFIG = Config(threshold=0.7, pass_runs=3, max_reruns=2, max_heals_default=3)


class NotFoundError(LookupError):
    """Raised when an ``update`` targets a row that does not exist."""


def _as_utc(value: datetime) -> datetime:
    """SQLite drops tzinfo; every stored time is UTC."""
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


class _Repository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def _commit(self, row: object | None = None) -> None:
        self._session.commit()
        if row is not None:
            self._session.refresh(row)


class StoryRepository(_Repository):
    _FIELDS = (
        "title",
        "description",
        "acceptance_criteria",
        "priority",
        "story_points",
        "status",
    )

    @staticmethod
    def _to_schema(row: StoryModel) -> Story:
        return Story(
            key=row.key,
            title=row.title,
            description=row.description or "",
            acceptance_criteria=list(row.acceptance_criteria or []),
            priority=row.priority,
            story_points=row.story_points,
            status=row.status,
        )

    def _row(self, key: str) -> StoryModel | None:
        return self._session.scalar(select(StoryModel).where(StoryModel.key == key))

    def _apply(self, row: StoryModel, story: Story) -> None:
        for name in self._FIELDS:
            setattr(row, name, getattr(story, name))

    def add(self, story: Story, imported_by: int | None = None) -> Story:
        row = StoryModel(key=story.key, imported_by_id=imported_by)
        self._apply(row, story)
        self._session.add(row)
        self._commit(row)
        return self._to_schema(row)

    def get(self, key: str) -> Story | None:
        row = self._row(key)
        return self._to_schema(row) if row else None

    def list(self) -> list[Story]:
        rows = self._session.scalars(select(StoryModel).order_by(StoryModel.key))
        return [self._to_schema(row) for row in rows]

    def update(self, story: Story) -> Story:
        row = self._row(story.key)
        if row is None:
            raise NotFoundError(f"Story {story.key} not found.")
        self._apply(row, story)
        self._commit(row)
        return self._to_schema(row)

    def upsert_many(self, stories: list[Story], imported_by: int | None) -> list[Story]:
        """Insert new stories and refresh existing ones in one transaction."""
        for story in stories:
            row = self._row(story.key)
            if row is None:
                row = StoryModel(key=story.key)
                self._session.add(row)
            self._apply(row, story)
            row.imported_by_id = imported_by
            row.imported_at = datetime.now(timezone.utc)
        self._commit()
        return stories


class FeedbackRepository(_Repository):
    def add(self, feedback: Feedback) -> Feedback:
        row = FeedbackModel(**feedback.model_dump(exclude={"id", "created_at"}))
        self._session.add(row)
        self._commit(row)
        return Feedback.model_validate(row)

    def get(self, feedback_id: int) -> Feedback | None:
        row = self._session.get(FeedbackModel, feedback_id)
        return Feedback.model_validate(row) if row else None

    def list(self, story_key: str, track: str | None = None) -> list[Feedback]:
        """Feedback history of a story, oldest first, optionally per track."""
        query = select(FeedbackModel).where(FeedbackModel.story_key == story_key)
        if track is not None:
            query = query.where(FeedbackModel.track == track)
        rows = self._session.scalars(query.order_by(FeedbackModel.id))
        return [Feedback.model_validate(row) for row in rows]

    def update(self, feedback: Feedback) -> Feedback:
        row = self._session.get(FeedbackModel, feedback.id) if feedback.id else None
        if row is None:
            raise NotFoundError(f"Feedback {feedback.id} not found.")
        row.source, row.track, row.text = feedback.source, feedback.track, feedback.text
        self._commit(row)
        return Feedback.model_validate(row)


class RunRepository(_Repository):
    @staticmethod
    def _to_schema(row: RunModel) -> RunResult:
        return RunResult(
            story_key=row.story_key,
            run_number=row.run_number,
            passed=row.passed,
            failures=[Failure(**item) for item in row.failures or []],
            environment_error=row.environment_error,
            log_path=row.log_path,
        )

    def _row(self, story_key: str, run_number: int) -> RunModel | None:
        return self._session.scalar(
            select(RunModel).where(
                RunModel.story_key == story_key, RunModel.run_number == run_number
            )
        )

    @staticmethod
    def _apply(row: RunModel, result: RunResult) -> None:
        row.passed = result.passed
        row.environment_error = result.environment_error
        row.failures = [failure.model_dump() for failure in result.failures]
        row.log_path = result.log_path

    def add(self, result: RunResult) -> RunResult:
        row = RunModel(story_key=result.story_key, run_number=result.run_number)
        self._apply(row, result)
        self._session.add(row)
        self._commit(row)
        return self._to_schema(row)

    def get(self, story_key: str, run_number: int) -> RunResult | None:
        row = self._row(story_key, run_number)
        return self._to_schema(row) if row else None

    def list(self, story_key: str) -> list[RunResult]:
        rows = self._session.scalars(
            select(RunModel)
            .where(RunModel.story_key == story_key)
            .order_by(RunModel.run_number)
        )
        return [self._to_schema(row) for row in rows]

    def update(self, result: RunResult) -> RunResult:
        row = self._row(result.story_key, result.run_number)
        if row is None:
            raise NotFoundError(
                f"Run {result.run_number} of {result.story_key} not found."
            )
        self._apply(row, result)
        self._commit(row)
        return self._to_schema(row)


class ArtifactRepository(_Repository):
    def add(self, artifact: Artifact) -> Artifact:
        row = ArtifactModel(**artifact.model_dump(exclude={"id", "created_at"}))
        self._session.add(row)
        self._commit(row)
        return Artifact.model_validate(row)

    def get(self, artifact_id: int) -> Artifact | None:
        row = self._session.get(ArtifactModel, artifact_id)
        return Artifact.model_validate(row) if row else None

    def list(self, story_key: str, kind: str | None = None) -> list[Artifact]:
        query = select(ArtifactModel).where(ArtifactModel.story_key == story_key)
        if kind is not None:
            query = query.where(ArtifactModel.kind == kind)
        rows = self._session.scalars(query.order_by(ArtifactModel.id))
        return [Artifact.model_validate(row) for row in rows]

    def update(self, artifact: Artifact) -> Artifact:
        row = self._session.get(ArtifactModel, artifact.id) if artifact.id else None
        if row is None:
            raise NotFoundError(f"Artifact {artifact.id} not found.")
        row.kind, row.file_path = artifact.kind, artifact.file_path
        self._commit(row)
        return Artifact.model_validate(row)


class UserRepository(_Repository):
    """Users and their Atlassian tokens, which are encrypted before storage."""

    def __init__(self, session: Session, cipher: TokenCipher | None = None) -> None:
        super().__init__(session)
        self._cipher = cipher

    @property
    def _required_cipher(self) -> TokenCipher:
        if self._cipher is None:
            raise RuntimeError("A TokenCipher is required to read or write tokens.")
        return self._cipher

    def _row(self, user_id: int) -> UserModel:
        row = self._session.get(UserModel, user_id)
        if row is None:
            raise NotFoundError(f"User {user_id} not found.")
        return row

    def add(self, user: User) -> User:
        row = UserModel(**user.model_dump(exclude={"id"}))
        row.role = user.role.value
        self._session.add(row)
        self._commit(row)
        return User.model_validate(row)

    def get(self, user_id: int) -> User | None:
        row = self._session.get(UserModel, user_id)
        return User.model_validate(row) if row else None

    def get_by_account_id(self, account_id: str) -> User | None:
        row = self._session.scalar(
            select(UserModel).where(UserModel.atlassian_account_id == account_id)
        )
        return User.model_validate(row) if row else None

    def list(self) -> list[User]:
        rows = self._session.scalars(select(UserModel).order_by(UserModel.id))
        return [User.model_validate(row) for row in rows]

    def update(self, user: User) -> User:
        row = self._row(user.id)
        row.name, row.email = user.name, user.email
        row.role = user.role.value
        row.jira_site_id = user.jira_site_id
        self._commit(row)
        return User.model_validate(row)

    def set_role(self, user_id: int, role: Role) -> User:
        row = self._row(user_id)
        row.role = role.value
        self._commit(row)
        return User.model_validate(row)

    def save_tokens(self, user_id: int, tokens: AtlassianTokens) -> None:
        cipher = self._required_cipher
        row = self._row(user_id)
        row.access_token_encrypted = cipher.encrypt(tokens.access_token)
        if tokens.refresh_token:
            row.refresh_token_encrypted = cipher.encrypt(tokens.refresh_token)
        row.token_expires_at = tokens.expires_at
        self._commit(row)

    def get_tokens(self, user_id: int) -> AtlassianTokens | None:
        row = self._row(user_id)
        if not row.access_token_encrypted or row.token_expires_at is None:
            return None
        cipher = self._required_cipher
        refresh = row.refresh_token_encrypted
        return AtlassianTokens(
            access_token=cipher.decrypt(row.access_token_encrypted),
            refresh_token=cipher.decrypt(refresh) if refresh else None,
            expires_at=_as_utc(row.token_expires_at),
        )


class ConfigRepository(_Repository):
    """The single config row; created with defaults on first read."""

    _ROW_ID = 1

    def _row(self) -> ConfigModel:
        row = self._session.get(ConfigModel, self._ROW_ID)
        if row is None:
            row = ConfigModel(id=self._ROW_ID, **DEFAULT_CONFIG.model_dump())
            self._session.add(row)
            self._commit(row)
        return row

    @staticmethod
    def _to_schema(row: ConfigModel) -> Config:
        return Config(
            threshold=row.threshold,
            pass_runs=row.pass_runs,
            max_reruns=row.max_reruns,
            max_heals_default=row.max_heals_default,
        )

    def get(self) -> Config:
        return self._to_schema(self._row())

    def update(self, config: Config) -> Config:
        row = self._row()
        for name, value in config.model_dump().items():
            setattr(row, name, value)
        self._commit(row)
        return self._to_schema(row)

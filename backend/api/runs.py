"""Runs API: start a run, follow it, decide about it and open its files.

A run continues in the background after the answer is sent, and its state is
saved after every step. Every endpoint answers 404 for a story that the user's
own Jira did not return.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from fastapi.responses import PlainTextResponse
from pymongo.database import Database

from backend.api.stories import SiteQuery, StoryRepoDep, my_story
from backend.approval import WrongStatusError, approve, require_status, take_over
from backend.auth import (
    CurrentUser,
    ExpertUser,
    JiraAccessService,
    SettingsDep,
    UsersDep,
    get_jira_access_service,
)
from backend.db import get_database
from backend.designer import TRACKS, Designer, MissingCriteriaError, require_criteria
from backend.domain import (
    Artifact,
    ArtifactInfo,
    Rejection,
    RunRequest,
    RunSummary,
    User,
)
from backend.jira_comments import OUTCOMES, CommentPoster, JiraCommenter, post_comment
from backend.pipeline import Parts, PartsMissingError, build_designer, get_parts
from backend.repositories import ArtifactRepository, NotFoundError
from backend.schemas import Person, StoryRun, Track
from backend.story_runs import (
    ActiveRunError,
    RunChangedError,
    StoryRunRepository,
)

logger = logging.getLogger(__name__)

story_router = APIRouter(prefix="/stories/{key}/runs", tags=["runs"])
router = APIRouter(prefix="/runs/{run_id}", tags=["runs"])

DatabaseDep = Annotated[Database, Depends(get_database)]
PartsDep = Annotated[Parts, Depends(get_parts)]


def get_run_repository(db: DatabaseDep) -> StoryRunRepository:
    return StoryRunRepository(db)


RunsDep = Annotated[StoryRunRepository, Depends(get_run_repository)]


def get_comment_poster() -> CommentPoster:
    return post_comment


def get_commenter(
    runs: RunsDep,
    settings: SettingsDep,
    access: Annotated[JiraAccessService, Depends(get_jira_access_service)],
    post: Annotated[CommentPoster, Depends(get_comment_poster)],
) -> JiraCommenter:
    return JiraCommenter(runs, access, settings, post)


CommenterDep = Annotated[JiraCommenter, Depends(get_commenter)]


def get_my_run(
    run_id: str,
    user: CurrentUser,
    runs: RunsDep,
    stories: StoryRepoDep,
    users: UsersDep,
    commenter: CommenterDep,
    background: BackgroundTasks,
) -> StoryRun:
    run = runs.get(run_id)
    if (
        run is None
        or run.site_id is None
        or stories.get_for_user(run.story_key, user.id, run.site_id) is None
    ):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Run not found.")
    return _fresh(run, runs, users, commenter, background)


MyRun = Annotated[StoryRun, Depends(get_my_run)]


# --------------------------------------------------------------------------- #
# The runs of a story
# --------------------------------------------------------------------------- #
@story_router.get("", response_model=list[RunSummary], summary="Run history, newest first")
def list_runs(
    key: str,
    user: CurrentUser,
    stories: StoryRepoDep,
    runs: RunsDep,
    users: UsersDep,
    commenter: CommenterDep,
    background: BackgroundTasks,
    site_id: SiteQuery = None,
) -> list[StoryRun]:
    _, site = my_story(key, user, stories, site_id)
    return [_fresh(run, runs, users, commenter, background) for run in runs.list(key, site)]


@story_router.post(
    "", response_model=StoryRun, status_code=status.HTTP_202_ACCEPTED, summary="Verify a story"
)
def start_run(
    key: str,
    body: RunRequest,
    user: CurrentUser,
    stories: StoryRepoDep,
    runs: RunsDep,
    users: UsersDep,
    db: DatabaseDep,
    parts: PartsDep,
    commenter: CommenterDep,
    background: BackgroundTasks,
    site_id: SiteQuery = None,
) -> StoryRun:
    story, site = my_story(key, user, stories, site_id)
    try:
        require_criteria(story)
        designer = build_designer(db, parts)
        for run in runs.list(key, site):
            _fresh(run, runs, users, commenter, background)
        run = designer.start(
            key,
            site_id=site,
            interface_skeleton=body.interface_skeleton,
            started_by=_person(user),
        )
    except (MissingCriteriaError, ActiveRunError) as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    except PartsMissingError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from None
    background.add_task(_work, designer, run, TRACKS, runs, users, commenter)
    return run


# --------------------------------------------------------------------------- #
# One run
# --------------------------------------------------------------------------- #
@router.get("", response_model=StoryRun, summary="A run with all its attempts")
def read_run(run: MyRun) -> StoryRun:
    return run


@router.post("/approve", response_model=StoryRun, summary="Accept the evidence (expert)")
def approve_run(
    expert: ExpertUser,
    run: MyRun,
    runs: RunsDep,
    commenter: CommenterDep,
    background: BackgroundTasks,
) -> StoryRun:
    try:
        run = approve(runs, run.run_id, _person(expert))
    except (WrongStatusError, RunChangedError) as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    background.add_task(commenter.report, run, expert)
    return run


@router.post("/reject", response_model=StoryRun, summary="Send tracks back (expert)")
def reject_run(
    body: Rejection,
    expert: ExpertUser,
    run: MyRun,
    runs: RunsDep,
    users: UsersDep,
    db: DatabaseDep,
    parts: PartsDep,
    commenter: CommenterDep,
    background: BackgroundTasks,
) -> StoryRun:
    try:
        require_status(runs, run.run_id, "awaiting_approval")
        designer = build_designer(db, parts)
        run, tracks = designer.reject(run.run_id, _person(expert), body.tracks, body.feedback)
    except (WrongStatusError, RunChangedError, MissingCriteriaError) as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    except PartsMissingError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from None
    if tracks:
        background.add_task(_work, designer, run, tracks, runs, users, commenter)
    else:
        background.add_task(commenter.report, run, _starter(run, users))
    return run


@router.post("/take-over", response_model=StoryRun, summary="Finish by hand (expert)")
def take_over_run(expert: ExpertUser, run: MyRun, runs: RunsDep) -> StoryRun:
    try:
        return take_over(runs, run.run_id, _person(expert))
    except (WrongStatusError, RunChangedError) as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None


@router.post("/jira-comment", response_model=StoryRun, summary="Report the outcome in Jira again")
def retry_jira_comment(
    user: CurrentUser, run: MyRun, runs: RunsDep, commenter: CommenterDep
) -> StoryRun:
    if not commenter.enabled:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Jira comments are turned off. Set JIRA_COMMENTS=true on the server.",
        )
    if run.status not in OUTCOMES:
        raise HTTPException(status.HTTP_409_CONFLICT, "This run has no outcome yet.")
    commenter.report(run, user)
    return runs.get(run.run_id) or run


# --------------------------------------------------------------------------- #
# Its files
# --------------------------------------------------------------------------- #
@router.get("/artifacts", response_model=list[ArtifactInfo], summary="The files of a run")
def list_run_artifacts(run: MyRun, db: DatabaseDep) -> list[Artifact]:
    return ArtifactRepository(db).list_by_ids(run.artifact_ids)


@router.get("/artifacts/{artifact_id}", response_class=PlainTextResponse, summary="One file")
def read_artifact(artifact_id: int, run: MyRun, db: DatabaseDep) -> PlainTextResponse:
    artifact = ArtifactRepository(db).get(artifact_id) if artifact_id in run.artifact_ids else None
    if artifact is None or artifact.content is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "File not found.")
    # Plain text that no browser may guess to be a page: a model wrote it.
    return PlainTextResponse(
        artifact.content,
        headers={
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": f'inline; filename="{artifact.file_name}"',
        },
    )


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _person(user: User) -> Person:
    return Person(id=user.id, name=user.name)


def _starter(run: StoryRun, users: UsersDep) -> User | None:
    return users.get(run.started_by.id) if run.started_by else None


def _fresh(
    run: StoryRun,
    runs: StoryRunRepository,
    users: UsersDep,
    commenter: JiraCommenter,
    background: BackgroundTasks,
) -> StoryRun:
    """The run, escalated first if its server stopped in the middle of it."""
    try:
        if runs.escalate_if_stale(run):
            background.add_task(commenter.report, run, _starter(run, users))
    except RunChangedError:
        return runs.get(run.run_id) or run
    return run


def _work(
    designer: Designer,
    run: StoryRun,
    tracks: Iterable[Track],
    runs: StoryRunRepository,
    users: UsersDep,
    commenter: JiraCommenter,
) -> None:
    """Runs after the answer was sent, so every error must end up in the run."""
    try:
        try:
            designer.execute(run, tracks)
        except (NotFoundError, MissingCriteriaError) as exc:  # changed by a sync
            run.escalation_reason = str(exc)
            runs.set_status(run, "escalated")
        except RunChangedError:
            raise
        except Exception:
            logger.exception("Run %s stopped", run.run_id)
            run.escalation_reason = "An unexpected error stopped this run. See the server log."
            runs.set_status(run, "escalated")
    except RunChangedError:
        logger.warning("Run %s was closed while it was working", run.run_id)
        return
    if run.status == "escalated":
        commenter.report(run, _starter(run, users))

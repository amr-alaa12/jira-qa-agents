"""Reports the outcome of a run as a comment on its Jira story.

The comment is written with the token of a signed-in user, so Jira shows it
under that person's name. It never contains code or tests.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any
from urllib.parse import quote, urlencode

import httpx

from backend.auth import JiraAccessError, JiraAccessService, UnknownJiraSiteError
from backend.domain import User
from backend.jira_connector import JiraConnectorError
from backend.schemas import GeneratedOutput, StoryRun
from backend.settings import Settings
from backend.story_runs import StoryRunRepository

logger = logging.getLogger(__name__)

API_URL = "https://api.atlassian.com/ex/jira/{cloud_id}/rest/api/3/issue/{key}/comment"
OUTCOMES = {"passed": "Verified", "escalated": "Escalated", "taken_over": "Escalated"}
_LONGEST_REASON = 500

# post(story_key, access_token, cloud_id, body)
CommentPoster = Callable[[str, str, str, dict[str, Any]], None]


def post_comment(
    story_key: str,
    access_token: str,
    cloud_id: str,
    body: dict[str, Any],
    http: httpx.Client | None = None,
) -> None:
    if http is None:
        with httpx.Client(timeout=30) as client:
            return post_comment(story_key, access_token, cloud_id, body, client)
    try:
        response = http.post(
            API_URL.format(cloud_id=cloud_id, key=quote(story_key, safe="")),
            json={"body": body},
            headers={"Authorization": f"Bearer {access_token}", "Accept": "application/json"},
        )
    except httpx.HTTPError as exc:
        raise JiraConnectorError("Jira could not be reached.") from exc
    if response.status_code in (401, 403):
        raise JiraConnectorError(
            "Jira did not allow the comment. Sign out and in again, "
            "and check that you may comment on this story."
        )
    if response.status_code == 404:
        raise JiraConnectorError("Jira does not have this story, or you cannot see it.")
    if response.is_error:
        raise JiraConnectorError(f"Jira answered with status {response.status_code}.")


class JiraCommenter:
    def __init__(
        self,
        runs: StoryRunRepository,
        access: JiraAccessService,
        settings: Settings,
        post: CommentPoster = post_comment,
    ) -> None:
        self._runs = runs
        self._access = access
        self._settings = settings
        self._post = post

    @property
    def enabled(self) -> bool:
        return self._settings.jira_comments

    def report(self, run: StoryRun, author: User | None) -> None:
        """Post the outcome once. A failure is saved with the run, never raised."""
        if not self.enabled or run.status not in OUTCOMES or not self._runs.claim_comment(run.run_id):
            return
        try:
            if author is None:
                raise JiraConnectorError("The person who started this run no longer exists.")
            token, cloud_id = self._access.get_jira_access(author, run.site_id)
            body = comment_body(run, run_link(self._settings.frontend_url, run))
            self._post(run.story_key, token, cloud_id, body)
        except (JiraAccessError, JiraConnectorError, UnknownJiraSiteError) as exc:
            self._runs.finish_comment(run.run_id, error=str(exc))
        except Exception:
            logger.exception("Could not report run %s in Jira", run.run_id)
            self._runs.finish_comment(run.run_id, error="Unexpected error. See the server log.")
        else:
            self._runs.finish_comment(run.run_id)


def run_link(frontend_url: str, run: StoryRun) -> str:
    query = urlencode({"site": run.site_id, "story": run.story_key, "run": run.run_id})
    return f"{frontend_url}/?{query}"


def comment_body(run: StoryRun, link: str) -> dict[str, Any]:
    """The comment in Atlassian Document Format."""
    lines = [f"Heals used: {run.heals_used} of {run.max_heals}"]
    for name, output in (("Tests", run.tests), ("Code", run.code)):
        score = _final_score(run, output)
        if score is not None:
            lines.append(f"{name} score: {score:.2f}")
    if run.status == "passed":
        approval = run.decisions[-1] if run.decisions else None
        if approval and approval.expert:
            lines.append(f"Approved by: {approval.expert.name}")
    elif run.escalation_reason:
        reason = run.escalation_reason
        if len(reason) > _LONGEST_REASON:
            reason = reason[:_LONGEST_REASON] + "..."
        lines.append(f"Reason: {reason}")
    return {
        "type": "doc",
        "version": 1,
        "content": [
            _paragraph(_text(f"Jira QA Agents: {OUTCOMES[run.status]}", {"type": "strong"})),
            *(_paragraph(_text(line)) for line in lines),
            _paragraph(
                _text("Open the run and its files", {"type": "link", "attrs": {"href": link}})
            ),
        ],
    }


def _final_score(run: StoryRun, output: GeneratedOutput | None) -> float | None:
    if output is None:
        return None
    mine = [s for s in run.scores if (s.track, s.model) == (output.track, output.model)]
    return mine[-1].score if mine else None


def _paragraph(*content: dict[str, Any]) -> dict[str, Any]:
    return {"type": "paragraph", "content": list(content)}


def _text(text: str, *marks: dict[str, Any]) -> dict[str, Any]:
    return {"type": "text", "text": text} | ({"marks": list(marks)} if marks else {})

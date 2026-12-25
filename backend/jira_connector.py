"""Reads stories from a user's own Jira, with the token from their sign-in."""

from __future__ import annotations

import re
from typing import Any

import httpx

from backend.schemas import Story
from backend.settings import get_settings

API_URL = "https://api.atlassian.com/ex/jira/{cloud_id}/rest/api/3/search/jql"
_PROJECT_KEY = re.compile(r"[A-Za-z][A-Za-z0-9_]*")
_CUSTOM_FIELD = re.compile(r"customfield_\d+")
_BULLET = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s*")
_CHECKBOX = re.compile(r"^\[[ xX]\]\s*")
_CRITERIA_HEADING = re.compile(r"^acceptance\s+criteria\s*:?\s*$", re.I)
_NEXT_HEADING = re.compile(
    r"^(description|attachments|comments|definition of done|notes|steps)\s*:?\s*$", re.I
)


class JiraConnectorError(RuntimeError):
    """Jira refused the request or could not be reached."""


def fetch_stories(
    project_key: str, access_token: str, cloud_id: str, http: httpx.Client | None = None
) -> list[Story]:
    """Every issue of the project that this user can see, newest first."""
    if not _PROJECT_KEY.fullmatch(project_key):  # it becomes part of the JQL query
        raise JiraConnectorError(f"{project_key!r} is not a Jira project key.")
    if http is None:
        with httpx.Client(timeout=30) as client:
            return fetch_stories(project_key, access_token, cloud_id, client)

    ac_field = get_settings().jira_ac_field
    sp_field = get_settings().jira_story_points_field
    fields = ["summary", "description", "priority", "status"]
    if _CUSTOM_FIELD.fullmatch(ac_field):
        fields.append(ac_field)
    if _CUSTOM_FIELD.fullmatch(sp_field):
        fields.append(sp_field)
    body: dict[str, Any] = {
        "jql": f'project = "{project_key}" ORDER BY created DESC',
        "fields": fields,
        "maxResults": 100,
    }
    stories: list[Story] = []
    while True:
        page = _search(http, cloud_id, access_token, body)
        stories += [_to_story(issue, ac_field, sp_field) for issue in page.get("issues", [])]
        if not page.get("nextPageToken"):
            return stories
        body["nextPageToken"] = page["nextPageToken"]



def _search(
    http: httpx.Client, cloud_id: str, access_token: str, body: dict[str, Any]
) -> dict[str, Any]:
    try:
        response = http.post(
            API_URL.format(cloud_id=cloud_id),
            json=body,
            headers={"Authorization": f"Bearer {access_token}", "Accept": "application/json"},
        )
    except httpx.HTTPError as exc:
        raise JiraConnectorError("Jira could not be reached.") from exc
    if response.status_code == 400:
        raise JiraConnectorError("Jira does not know this project, or you cannot see it.")
    if response.status_code in (401, 403):
        raise JiraConnectorError("Jira denied access. Sign in again.")
    if response.is_error:
        raise JiraConnectorError(f"Jira answered with status {response.status_code}.")
    return response.json()


def _to_story(issue: dict[str, Any], ac_field: str, sp_field: str = "") -> Story:
    fields = issue.get("fields") or {}
    description, criteria = split_criteria(fields.get("description"))
    if raw := fields.get(ac_field):
        criteria = _clean_lines(adf_to_text(raw)) or criteria
    raw_sp = fields.get(sp_field) if sp_field else None
    story_points = float(raw_sp) if isinstance(raw_sp, (int, float)) else None
    return Story(
        key=issue["key"],
        title=fields.get("summary") or "",
        description=description,
        acceptance_criteria=criteria,
        priority=(fields.get("priority") or {}).get("name"),
        story_points=story_points,
        status=(fields.get("status") or {}).get("name"),
    )



def adf_to_text(value: Any) -> str:
    """Atlassian Document Format (or plain text) as readable lines."""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "\n".join(text for item in value if (text := adf_to_text(item)))
    if not isinstance(value, dict):
        return ""
    if value.get("type") == "text":
        return value.get("text", "")
    if value.get("type") == "hardBreak":
        return "\n"
    parts = [text for child in value.get("content", []) if (text := adf_to_text(child))]
    if value.get("type") in ("paragraph", "heading"):
        # Bold or linked words are separate nodes of one sentence.
        return "".join(parts)
    if value.get("type") in ("bulletList", "orderedList"):
        return "\n".join(f"- {part}" for part in parts)
    return "\n".join(parts)


def split_criteria(description: Any) -> tuple[str, list[str]]:
    """The description without its "Acceptance criteria" section, and the criteria."""
    kept: list[str] = []
    criteria: list[str] = []
    collecting = False
    for line in adf_to_text(description).splitlines():
        text = _BULLET.sub("", line).strip()
        if _CRITERIA_HEADING.match(text):
            collecting = True
            continue
        if collecting and _NEXT_HEADING.match(text):
            collecting = False
        if collecting:
            criteria += _clean_lines(line)
        else:
            kept.append(line.rstrip())
    return "\n".join(kept).strip(), criteria


def extract_criteria(description: Any) -> list[str]:
    return split_criteria(description)[1]


def _clean_lines(text: str) -> list[str]:
    cleaned = (_CHECKBOX.sub("", _BULLET.sub("", line).strip()) for line in text.splitlines())
    return [line for line in cleaned if line]

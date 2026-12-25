"""The Jira connector against a fake HTTP transport."""

from __future__ import annotations

import json

import httpx
import pytest

from backend.jira_connector import JiraConnectorError, fetch_stories, split_criteria


def text(value, **extra):
    return {"type": "text", "text": value, **extra}


def paragraph(*nodes):
    return {"type": "paragraph", "content": list(nodes)}


DESCRIPTION = {
    "type": "doc",
    "content": [
        paragraph(text("As a shopper, I want "), text("free", marks=[{"type": "strong"}]),
                  text(" shipping.")),
        {"type": "heading", "content": [text("Acceptance Criteria")]},
        {"type": "bulletList", "content": [
            {"type": "listItem", "content": [paragraph(text("Under 5 kg cost 5"))]},
            {"type": "listItem", "content": [paragraph(text("[ ] Above 20 kg are free"))]},
        ]},
        {"type": "heading", "content": [text("Notes")]},
        paragraph(text("Ask sales.")),
    ],
}


def client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_criteria_are_taken_out_of_the_description():
    description, criteria = split_criteria(DESCRIPTION)
    assert description == "As a shopper, I want free shipping.\nNotes\nAsk sales."
    assert criteria == ["Under 5 kg cost 5", "Above 20 kg are free"]


def test_every_page_is_read_with_the_users_token():
    requests = []

    def handler(request):
        requests.append(request)
        body = json.loads(request.content)
        if "nextPageToken" not in body:
            fields = {"summary": "Shipping", "description": DESCRIPTION,
                      "priority": {"name": "High"}, "status": {"name": "To Do"}}
            return httpx.Response(
                200, json={"issues": [{"key": "KAN-2", "fields": fields}], "nextPageToken": "p2"}
            )
        empty = {"summary": "Empty", "description": None, "priority": None}
        return httpx.Response(200, json={"issues": [{"key": "KAN-1", "fields": empty}]})

    stories = fetch_stories("KAN", "user-token", "cloud-1", client(handler))
    assert [story.key for story in stories] == ["KAN-2", "KAN-1"]
    assert (stories[0].priority, stories[0].status) == ("High", "To Do")
    assert stories[1].acceptance_criteria == []
    assert "/ex/jira/cloud-1/" in str(requests[0].url)
    assert requests[0].headers["Authorization"] == "Bearer user-token"


@pytest.mark.parametrize("status", [400, 401, 403, 500])
def test_jira_errors_are_reported(status):
    with pytest.raises(JiraConnectorError):
        fetch_stories("KAN", "t", "c", client(lambda _: httpx.Response(status)))


def test_the_project_key_cannot_change_the_query():
    with pytest.raises(JiraConnectorError, match="not a Jira project key"):
        fetch_stories('KAN" OR project = "SECRET', "t", "c", client(None))

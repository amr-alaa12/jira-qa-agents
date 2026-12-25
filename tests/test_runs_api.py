"""The Runs API: starting, history, human decisions, files and Jira comments."""

from __future__ import annotations

import dataclasses
import json
from datetime import timedelta

import httpx
import pytest

from backend import artifacts
from backend.api.runs import get_comment_poster
from backend.api.stories import get_story_fetcher
from backend.approval import take_over
from backend.designer import Designer
from backend.jira_comments import post_comment
from backend.jira_connector import JiraConnectorError
from backend.main import app
from backend.models import utcnow
from backend.pipeline import Parts, get_parts
from backend.repositories import FeedbackRepository, StoryRepository
from backend.schemas import Person, Story, StoryRun
from backend.settings import ATLASSIAN_SCOPES, Settings, get_settings
from backend.story_runs import RunChangedError, StoryRunRepository
from tests.conftest import OTHER_SITE_ID, SITE_ID, auth_header, sign_in
from tests.test_designer import (
    FakeGenerator,
    FakeReviewer,
    FakeSandbox,
    FakeTriage,
    broken_until,
)

BODY = {"interface_skeleton": "def total(prices):"}
REJECTION = {"tracks": ["code"], "feedback": "Round to two decimals."}


@pytest.fixture(autouse=True)
def artifacts_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(artifacts, "ARTIFACTS_DIR", tmp_path)


class Jira:
    """Records the comments instead of calling Jira."""

    def __init__(self):
        self.comments = []
        self.error = None

    def __call__(self, story_key, access_token, cloud_id, body):
        if self.error:
            raise self.error
        self.comments.append((story_key, access_token, cloud_id, json.dumps(body)))


class Api:
    """The API with fake parts, for a team lead and a human expert."""

    def __init__(self, client, atlassian, admin_token):
        self.client = client
        self.jira = Jira()
        self.stories = [
            Story(key="KAN-1", title="Total", acceptance_criteria=["AC1"], story_points=3),
            Story(key="KAN-2", title="No criteria", acceptance_criteria=[" "]),
        ]
        app.dependency_overrides[get_story_fetcher] = lambda: lambda *_: self.stories
        app.dependency_overrides[get_comment_poster] = lambda: self.jira
        self.settings(jira_comments=True)
        self.lead = sign_in(client, atlassian, "lead", "acc-lead", "lead@example.com")
        self.expert = sign_in(client, atlassian, "expert", "acc-expert", "expert@example.com")
        expert_id = self.expert["user"]["id"]
        role = client.put(
            f"/users/{expert_id}/role",
            json={"role": "human_expert"},
            headers=auth_header(admin_token),
        )
        assert role.status_code == 200, role.text
        self.sync(self.lead)
        self.sync(self.expert)
        self.parts()

    def settings(self, **changes):
        settings = dataclasses.replace(get_settings(), **changes)
        app.dependency_overrides[get_settings] = lambda: settings

    def sync(self, who, site_id=SITE_ID):
        response = self.call(
            who, "post", "/stories/sync", json={"project_key": "KAN", "site_id": site_id}
        )
        assert response.status_code == 200, response.text

    def parts(self, **changes):
        self.code = FakeGenerator("code")
        parts = {
            "test_generator": FakeGenerator("tests"),
            "code_generator": self.code,
            "reviewer": FakeReviewer(),
            "sandbox": FakeSandbox(),
            "triage": FakeTriage(),
        }
        app.dependency_overrides[get_parts] = lambda: Parts(**(parts | changes))

    def call(self, who, method, path, **kwargs):
        headers = auth_header(who["access_token"])
        return getattr(self.client, method)(path, headers=headers, **kwargs)

    def start(self, key="KAN-1", who=None, **kwargs):
        return self.call(who or self.lead, "post", f"/stories/{key}/runs", json=BODY, **kwargs)

    def run(self):
        """Start a run and return its state after the background work."""
        response = self.start()
        assert response.status_code == 202, response.text
        assert response.json()["status"] == "generating"  # answered before the work
        return self.read(response.json()["run_id"])

    def escalated(self):
        self.parts(sandbox=FakeSandbox(broken_until("code", 99)))
        run = self.run()
        assert run["status"] == "escalated"
        return run

    def read(self, run_id, who=None):
        response = self.call(who or self.lead, "get", f"/runs/{run_id}")
        assert response.status_code == 200, response.text
        return response.json()

    def decide(self, run, action, who=None, **kwargs):
        return self.call(who or self.expert, "post", f"/runs/{run['run_id']}/{action}", **kwargs)


@pytest.fixture
def api(client, atlassian, admin_token):
    return Api(client, atlassian, admin_token)


# --------------------------------------------------------------------------- #
# FR05: starting
# --------------------------------------------------------------------------- #
def test_a_story_without_criteria_is_refused_with_the_reason(api, db):
    api.parts(sandbox=None)  # the story is checked first
    response = api.start("KAN-2")
    assert response.status_code == 409
    assert response.json()["detail"] == (
        "KAN-2 has no acceptance criteria. Add them in Jira and sync again."
    )
    assert StoryRunRepository(db).list("KAN-2") == []


def test_missing_parts_are_named(api, db):
    api.parts(sandbox=None, triage=None)
    response = api.start()
    assert response.status_code == 503
    assert response.json()["detail"].endswith("Not connected: Sandbox, Triage (Model D).")
    assert StoryRunRepository(db).list("KAN-1") == []


def test_the_real_parts_are_reported_as_missing(api):
    app.dependency_overrides.pop(get_parts)
    detail = api.start().json()["detail"]
    assert "Sandbox" not in detail
    for name in ("Reviewer", "Triage"):
        assert name in detail


def test_the_interface_is_required(api):
    response = api.call(
        api.lead, "post", "/stories/KAN-1/runs", json={"interface_skeleton": "  "}
    )
    assert response.status_code == 422


def test_one_unfinished_run_per_story(api):
    run = api.run()
    assert run["status"] == "awaiting_approval"
    again = api.start()
    assert again.status_code == 409 and "already has a run" in again.json()["detail"]
    assert api.decide(run, "approve").status_code == 200
    assert api.start().status_code == 202


def test_an_unexpected_error_escalates_the_run(api):
    class Broken:
        def run(self, *args):
            raise ZeroDivisionError("secret detail")

    api.parts(sandbox=Broken())
    run = api.run()
    assert run["status"] == "escalated"
    assert run["escalation_reason"] == "An unexpected error stopped this run. See the server log."


# --------------------------------------------------------------------------- #
# FR30, FR32: approve and reject
# --------------------------------------------------------------------------- #
def test_approving_verifies_the_story(api):
    run = api.run()
    approved = api.decide(run, "approve")
    assert approved.status_code == 200
    saved = api.read(run["run_id"])
    assert saved["status"] == "passed"
    [decision] = saved["decisions"]
    assert (decision["action"], decision["expert"]["name"]) == ("approved", "acc-expert")
    assert decision["at"]


def test_a_rejection_heals_only_the_chosen_track(api, db):
    run = api.run()
    response = api.decide(run, "reject", json=REJECTION)
    assert response.status_code == 200 and response.json()["status"] == "healing"

    saved = api.read(run["run_id"])
    assert (saved["status"], saved["heals_used"], saved["healed_tracks"]) == (
        "awaiting_approval", 1, ["code"],
    )
    assert [a["tracks"] for a in saved["attempts"]] == [["tests", "code"], ["code"]]
    assert saved["code"]["content"].startswith("code v2")
    assert saved["tests"]["content"].startswith("tests v1")
    assert api.code.briefs[-1].feedback == ["Round to two decimals."]
    assert api.code.briefs[-1].interface_skeleton == BODY["interface_skeleton"]
    [feedback] = FeedbackRepository(db).list("KAN-1", site_id=SITE_ID)
    assert (feedback.source, feedback.track) == ("human_expert", "code")


def test_a_rejection_never_shows_the_other_track(api):
    run = api.run()
    text = f"This test is wrong: {run['tests']['content']}"
    api.decide(run, "reject", json={"tracks": ["code"], "feedback": text})
    assert api.code.briefs[-1].feedback == ["This test is wrong: [removed]"]


def test_rejecting_without_enough_heals_escalates(api):
    run = api.run()  # 3 points: 2 heals
    assert api.decide(run, "reject", json=REJECTION).status_code == 200
    both = {"tracks": ["code", "tests"], "feedback": "Still wrong."}
    response = api.decide(run, "reject", json=both)
    assert response.json()["status"] == "escalated"
    saved = api.read(run["run_id"])
    assert saved["heals_used"] == 1
    assert "Rejected by the expert. No heals left" in saved["escalation_reason"]
    assert [d["action"] for d in saved["decisions"]] == ["rejected", "rejected"]
    assert len(api.jira.comments) == 1


@pytest.mark.parametrize(
    "body",
    [
        {"tracks": ["code"], "feedback": "   "},
        {"tracks": ["code"]},
        {"tracks": [], "feedback": "Wrong."},
        {"tracks": ["report"], "feedback": "Wrong."},
    ],
)
def test_a_rejection_needs_feedback_and_a_track(api, body):
    run = api.run()
    assert api.decide(run, "reject", json=body).status_code == 422
    assert api.read(run["run_id"])["status"] == "awaiting_approval"


def test_a_rejection_changes_nothing_when_a_part_is_missing(api, db):
    run = api.run()
    api.parts(triage=None)
    assert api.decide(run, "reject", json=REJECTION).status_code == 503
    assert api.read(run["run_id"]) == run
    assert FeedbackRepository(db).list("KAN-1") == []


@pytest.mark.parametrize("action", ["approve", "reject", "take-over"])
def test_only_experts_decide(api, action):
    run = api.run()
    response = api.decide(run, action, who=api.lead, json=REJECTION)
    assert response.status_code == 403
    assert api.read(run["run_id"])["status"] == "awaiting_approval"


def test_a_decision_needs_the_right_status(api):
    run = api.run()
    assert api.decide(run, "take-over").status_code == 409
    api.decide(run, "approve")
    for action in ("approve", "reject"):
        response = api.decide(run, action, json=REJECTION)
        assert response.status_code == 409
        assert "it is passed" in response.json()["detail"]


# --------------------------------------------------------------------------- #
# FR33: escalated runs
# --------------------------------------------------------------------------- #
def test_an_expert_sees_the_attempts_and_takes_over(api):
    run = api.escalated()
    first, second, third = run["attempts"]
    assert first["tracks"] == ["tests", "code"] and second["tracks"] == ["code"]
    assert first["run_numbers"] == [1, 2, 3] and third["run_numbers"] == [7, 8, 9]
    assert first["triage"] == [
        {"test_name": "test_story", "category": "code_bug", "reason": "wrong code."}
    ]
    assert first["feedback"] == {"code": "wrong code."}
    assert {score["track"] for score in second["scores"]} == {"code"}

    taken = api.decide(run, "take-over").json()
    assert taken["status"] == "taken_over"
    assert taken["decisions"][-1]["expert"]["name"] == "acc-expert"
    again = api.decide(run, "take-over")
    assert again.status_code == 409 and "it is taken over" in again.json()["detail"]


def test_the_first_of_two_decisions_wins(api, db):
    run = api.escalated()
    runs = StoryRunRepository(db)

    class ReadBeforeTheOther(StoryRunRepository):
        def get(self, run_id):
            old = super().get(run_id)
            take_over(runs, run_id, Person(id=1, name="First"))
            return old

    with pytest.raises(RunChangedError):
        take_over(ReadBeforeTheOther(db), run["run_id"], Person(id=2, name="Second"))
    [decision] = runs.get(run["run_id"]).decisions
    assert decision.expert.name == "First"


def _interrupt(db, run_id, minutes):
    db["story_runs"].update_one(
        {"_id": run_id},
        {
            "$set": {
                "status": "running",
                "active_key": f"{SITE_ID}/KAN-1",
                "updated_at": utcnow() - timedelta(minutes=minutes),
            }
        },
    )


def test_an_interrupted_run_is_escalated_and_frees_the_story(api, db):
    run = api.run()
    _interrupt(db, run["run_id"], minutes=59)
    assert api.read(run["run_id"])["status"] == "running"
    assert api.start().status_code == 409
    _interrupt(db, run["run_id"], minutes=61)
    assert api.start().status_code == 202
    old = api.read(run["run_id"])
    assert (old["status"], old["escalation_reason"]) == (
        "escalated", "The server stopped during this run.",
    )


def test_a_closed_run_is_not_overwritten_by_its_old_worker(db):
    StoryRepository(db).add(Story(key="KAN-1", title="T", acceptance_criteria=["a"]))
    runs = StoryRunRepository(db)

    class ClosesTheRun(FakeSandbox):
        def run(self, *args):
            [saved] = runs.list("KAN-1")
            runs.set_status(saved, "escalated")
            return super().run(*args)

    designer = Designer(
        db,
        test_generator=FakeGenerator("tests"),
        code_generator=FakeGenerator("code"),
        reviewer=FakeReviewer(),
        sandbox=ClosesTheRun(),
        triage=FakeTriage(),
    )
    with pytest.raises(RunChangedError):
        designer.run("KAN-1")
    assert runs.list("KAN-1")[0].status == "escalated"


# --------------------------------------------------------------------------- #
# FR36: history, and who may see it
# --------------------------------------------------------------------------- #
def test_history_is_newest_first(api):
    first = api.run()
    api.decide(first, "approve")
    second = api.escalated()
    history = api.call(api.lead, "get", "/stories/KAN-1/runs").json()
    assert [(r["run_id"], r["status"]) for r in history] == [
        (second["run_id"], "escalated"),
        (first["run_id"], "passed"),
    ]
    assert history[0]["started_by"]["name"] == "acc-lead"
    assert "attempts" not in history[0]


def test_runs_of_two_sites_with_the_same_key_stay_apart(api, db, open_sign_in):
    api.settings(allowed_jira_sites=(), jira_comments=True)
    run = api.run()
    api.decide(run, "reject", json=REJECTION)
    # The same key in another site, imported by the same person.
    StoryRepository(db).sync_for_user(
        api.lead["user"]["id"], "KAN", api.stories, site_id=OTHER_SITE_ID
    )
    history = StoryRunRepository(db).list("KAN-1", OTHER_SITE_ID)
    assert history == []
    code = FakeGenerator("code")
    api.parts(code_generator=code)
    designer = Designer(
        db,
        test_generator=FakeGenerator("tests"),
        code_generator=code,
        reviewer=FakeReviewer(),
        sandbox=FakeSandbox(),
        triage=FakeTriage(),
    )
    other = designer.run("KAN-1", site_id=OTHER_SITE_ID)
    assert code.briefs[0].feedback == []
    assert [r.run_number for r in other.run_results] == [1, 2, 3]
    # The expert's Jira did not return the story of the other site.
    assert api.call(api.expert, "get", f"/runs/{other.run_id}").status_code == 404
    assert api.read(other.run_id)["site_id"] == OTHER_SITE_ID


def test_a_story_that_is_not_mine_is_not_found(api, atlassian, client):
    run = api.run()
    [file, *_] = api.call(api.lead, "get", f"/runs/{run['run_id']}/artifacts").json()
    stranger = sign_in(client, atlassian, "other", "acc-other", "other@example.com")
    path = f"/runs/{run['run_id']}"
    for method, url in (
        ("get", path),
        ("get", f"{path}/artifacts"),
        ("get", f"{path}/artifacts/{file['id']}"),
        ("post", f"{path}/jira-comment"),
        ("get", "/stories/KAN-1/runs"),
        ("post", "/stories/KAN-1/runs"),
    ):
        kwargs = {"json": BODY} if url.endswith("/runs") and method == "post" else {}
        assert api.call(stranger, method, url, **kwargs).status_code == 404, url
        assert getattr(client, method)(url, **kwargs).status_code == 401, url


def test_a_run_started_by_a_script_is_not_shown(api, db):
    run = StoryRunRepository(db).save(StoryRun(run_id="old", story_key="KAN-1", max_heals=1))
    assert api.call(api.lead, "get", f"/runs/{run.run_id}").status_code == 404
    assert api.call(api.lead, "get", "/stories/KAN-1/runs").json() == []


# --------------------------------------------------------------------------- #
# FR35: files and the Jira comment
# --------------------------------------------------------------------------- #
def test_the_files_of_a_run_can_be_opened(api):
    run = api.run()
    path = f"/runs/{run['run_id']}/artifacts"
    files = api.call(api.lead, "get", path).json()
    assert [f["file_name"] for f in files] == [
        "tests_1.py", "code_1.py", "log_1.log", "report_1.json", "report_1.md",
    ]
    code = api.call(api.lead, "get", f"{path}/{files[1]['id']}")
    assert code.text == run["code"]["content"]
    assert code.headers["content-type"].startswith("text/plain")
    assert code.headers["x-content-type-options"] == "nosniff"


def test_a_file_of_another_run_is_not_found(api):
    first = api.run()
    api.decide(first, "approve")
    second = api.run()
    foreign = first["artifact_ids"][0]
    response = api.call(api.lead, "get", f"/runs/{second['run_id']}/artifacts/{foreign}")
    assert response.status_code == 404


def test_an_approved_run_is_reported_by_the_expert(api):
    run = api.run()
    assert api.jira.comments == []  # waiting for approval is not an outcome
    api.decide(run, "approve")
    [(key, token, site, text)] = api.jira.comments
    assert (key, site) == ("KAN-1", SITE_ID)
    assert token.startswith("access-expert")
    link = f"{get_settings().frontend_url}/?site={SITE_ID}&story=KAN-1&run={run['run_id']}"
    for expected in ("Verified", "Approved by: acc-expert", "Heals used: 0 of 2", "0.90", link):
        assert expected in text
    assert run["code"]["content"] not in text
    assert api.read(run["run_id"])["jira_comment"]["status"] == "posted"


def test_an_escalated_run_is_reported_by_the_person_who_started_it(api):
    api.escalated()
    [(_, token, _, text)] = api.jira.comments
    assert token.startswith("access-lead")
    assert "Escalated" in text and "Reason: No heals left for the code track" in text


def test_a_failed_comment_keeps_the_result_and_can_be_retried_once(api):
    api.jira.error = JiraConnectorError("Jira could not be reached.")
    run = api.run()
    api.decide(run, "approve")
    saved = api.read(run["run_id"])
    assert saved["status"] == "passed"
    assert saved["jira_comment"]["status"] == "failed"
    assert saved["jira_comment"]["error"] == "Jira could not be reached."

    api.jira.error = None
    for _ in range(2):
        retried = api.decide(run, "jira-comment", who=api.lead)
        assert retried.json()["jira_comment"]["status"] == "posted"
    assert len(api.jira.comments) == 1


def test_a_comment_needs_an_outcome(api):
    assert api.decide(api.run(), "jira-comment").status_code == 409


def test_comments_are_off_by_default(api):
    api.settings()
    run = api.run()
    api.decide(run, "approve")
    assert api.jira.comments == []
    assert api.read(run["run_id"])["jira_comment"] is None
    response = api.decide(run, "jira-comment")
    assert response.status_code == 503 and "JIRA_COMMENTS" in response.json()["detail"]


def test_write_access_is_only_requested_with_comments_on(monkeypatch):
    monkeypatch.setenv("JIRA_COMMENTS", "false")
    assert Settings.from_env().atlassian_scopes == ATLASSIAN_SCOPES
    monkeypatch.setenv("JIRA_COMMENTS", "true")
    settings = Settings.from_env()
    assert settings.jira_comments
    assert settings.atlassian_scopes == (*ATLASSIAN_SCOPES, "write:jira-work")


def test_post_comment_calls_the_jira_api():
    seen = []

    def answer(request):
        seen.append(request)
        return httpx.Response(201, json={"id": "1"})

    with httpx.Client(transport=httpx.MockTransport(answer)) as http:
        post_comment("KAN-1", "token", "cloud", {"type": "doc"}, http)
    [request] = seen
    assert str(request.url) == (
        "https://api.atlassian.com/ex/jira/cloud/rest/api/3/issue/KAN-1/comment"
    )
    assert request.headers["authorization"] == "Bearer token"
    assert json.loads(request.content) == {"body": {"type": "doc"}}


@pytest.mark.parametrize(
    "status, reason",
    [(401, "Sign out"), (403, "Sign out"), (404, "does not have"), (500, "status 500")],
)
def test_jira_errors_are_explained(status, reason):
    transport = httpx.MockTransport(lambda _: httpx.Response(status))
    with httpx.Client(transport=transport) as http, pytest.raises(JiraConnectorError, match=reason):
        post_comment("KAN-1", "token", "cloud", {}, http)


def test_sign_in_returns_to_the_linked_run(client):
    home = get_settings().frontend_url
    for target, expected in (
        (f"{home}/?site=a&story=KAN-1&run=b", 302),
        (f"{home}.evil.com/?run=b", 400),
        (f"{home}@evil.com/", 400),
    ):
        response = client.get(
            "/auth/atlassian/login", params={"next": target}, follow_redirects=False
        )
        assert response.status_code == expected, target

"""Model B from the API to its server. Only the neural network is replaced."""

from __future__ import annotations

import dataclasses
import threading
import time

import pytest
import uvicorn
from fastapi.testclient import TestClient

from ai_models.prompts import SYSTEM_GEN
from ai_models.server import model_b as server_app
from backend.api.stories import get_story_fetcher
from backend.designer import AgentError
from backend.main import app
from backend.model_generator import ModelGenerator, build_prompt
from backend.model_gateway import ModelGateway, OpenAICompatibleProvider
from backend.schemas import Brief, ModelRequest, Story
from backend.settings import get_settings
from tests.conftest import SITE_ID, auth_header

KEY = "test-model-b-key"
INTERFACE = "def shipping_fee(weight_kg):"
STORY = Story(
    key="KAN-1",
    title="Shipping fee",
    description="As a shopper, I want the shipping fee to depend on the cart weight.",
    acceptance_criteria=["Carts under 5 kg cost 5.", "AC2: Carts above 20 kg ship for free."],
)
REQUIREMENT = (
    "As a shopper, I want the shipping fee to depend on the cart weight.\n"
    "AC1: Carts under 5 kg cost 5.\n"
    "AC2: Carts above 20 kg ship for free.\n\n"
    "Interface in solution.py: def shipping_fee(weight_kg):"
)


class FakeAnswer:
    tokens_in, tokens_out, finished = 10, 5, True

    def __init__(self, text):
        self.text = text


class FakeModel:
    def __init__(self):
        self.calls = []
        self.answer = "```python\nx = 1\n```"

    def chat(self, messages, max_tokens):
        self.calls.append((messages, max_tokens))
        return FakeAnswer(self.answer)


@pytest.fixture
def model(monkeypatch):
    monkeypatch.setenv("MODEL_B_API_KEY", KEY)
    server_app.state.model = FakeModel()
    yield server_app.state.model
    server_app.state.model = None


@pytest.fixture
def server_url(model):
    """The real server on a real port, so the real gateway is tested too."""
    server = uvicorn.Server(uvicorn.Config(server_app, port=0, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        assert time.monotonic() < deadline, "the server did not start"
        time.sleep(0.01)
    port = server.servers[0].sockets[0].getsockname()[1]
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=10)


@pytest.fixture
def lead(client, lead_token, server_url, tmp_path, monkeypatch):
    """A signed-in user with one synced story and a running Model B server."""
    monkeypatch.setattr("backend.model_gateway.DEFAULT_LOG_PATH", tmp_path / "calls.jsonl")
    settings = dataclasses.replace(get_settings(), model_b_url=server_url)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_story_fetcher] = lambda: lambda *_: [STORY]
    client.headers.update(auth_header(lead_token))
    client.post("/stories/sync", json={"project_key": "KAN"})
    return client


# -- prompts --------------------------------------------------------------- #
def brief(track="code", **fields):
    return Brief(
        story_key="KAN-1",
        track=track,
        story_title=STORY.title,
        story_description=STORY.description,
        acceptance_criteria=STORY.acceptance_criteria,
        interface_skeleton=INTERFACE,
        **fields,
    )


def test_prompts_have_the_format_of_the_training_data():
    assert build_prompt(brief()) == f"TASK: write solution.py\n\nREQUIREMENT\n{REQUIREMENT}"
    assert build_prompt(brief("tests")).startswith("TASK: write test_solution.py with pytest.")


def test_a_previous_file_with_feedback_is_fixed():
    prompt = build_prompt(brief(previous_output="old code", feedback=["first", "latest"]))
    assert prompt.startswith("TASK: fix solution.py. Return the whole corrected file.")
    assert prompt.endswith("CURRENT solution.py\nold code\n\nFEEDBACK\nlatest")


def test_a_model_that_is_not_connected_only_loses_its_own_file():
    with pytest.raises(AgentError):
        ModelGenerator(ModelGateway()).generate(brief(), "A")


# -- server ---------------------------------------------------------------- #
def test_server_needs_the_key(model):
    body = {"model": "model_b", "messages": [{"role": "user", "content": "hi"}]}
    with TestClient(server_app) as server:
        assert server.post("/v1/chat/completions", json=body).status_code == 401
        wrong = server.post("/v1/chat/completions", json=body, headers=auth_header("wrong"))
        assert wrong.status_code == 401
        assert model.calls == []
        good = server.post("/v1/chat/completions", json=body, headers=auth_header(KEY))
        assert good.status_code == 200


def test_server_does_not_start_without_a_key(model, monkeypatch):
    monkeypatch.delenv("MODEL_B_API_KEY")
    with pytest.raises(RuntimeError, match="MODEL_B_API_KEY"):
        with TestClient(server_app):
            pass


# -- gateway --------------------------------------------------------------- #
def test_a_timeout_is_not_tried_again(tmp_path):
    class Slow(OpenAICompatibleProvider):
        calls = 0

        def call(self, request):
            self.calls += 1
            raise TimeoutError("timed out")

    slow = Slow("model_b", "http://unused")
    gateway = ModelGateway(log_path=tmp_path / "log.jsonl")
    gateway.register("B", slow)
    with pytest.raises(RuntimeError, match="in time"):
        gateway.generate(ModelRequest(model_name="B", prompt="x"))
    assert slow.calls == 1


def test_an_unwritable_log_does_not_lose_the_answer(tmp_path, server_url):
    blocker = tmp_path / "file"
    blocker.write_text("")
    gateway = ModelGateway(log_path=blocker / "log.jsonl")
    gateway.register("B", OpenAICompatibleProvider("model_b", f"{server_url}/v1", "MODEL_B_API_KEY"))
    assert "x = 1" in gateway.generate(ModelRequest(model_name="B", prompt="x")).text


# -- drafts API ------------------------------------------------------------ #
def test_write_then_fix_is_saved(lead, model, db):
    url = "/stories/KAN-1/drafts"
    first = lead.post(url, json={"track": "code", "interface_skeleton": INTERFACE})
    assert first.status_code == 201, first.text
    assert (first.json()["content"], first.json()["model"]) == ("x = 1", "B")
    messages, max_tokens = model.calls[0]
    assert messages[0] == {"role": "system", "content": SYSTEM_GEN}
    assert messages[1]["content"].endswith(REQUIREMENT)
    assert max_tokens == 900

    model.answer = "```python\nx = 2\n```"
    fix = {
        "track": "code",
        "interface_skeleton": INTERFACE,
        "fix_draft_id": first.json()["id"],
        "feedback": "assert 1 == 2",
    }
    second = lead.post(url, json=fix)
    assert second.json()["fixed_from"] == first.json()["id"]
    prompt = model.calls[1][0][1]["content"]
    assert "CURRENT solution.py\nx = 1" in prompt and "assert 1 == 2" in prompt

    assert [d["content"] for d in lead.get(url).json()] == ["x = 2", "x = 1"]
    assert db["drafts"].count_documents({"site_id": SITE_ID, "story_key": "KAN-1"}) == 2


def test_a_tests_request_cannot_fix_a_code_draft(lead):
    url = "/stories/KAN-1/drafts"
    code = lead.post(url, json={"track": "code", "interface_skeleton": INTERFACE}).json()
    body = {"track": "tests", "interface_skeleton": INTERFACE, "feedback": "wrong"}
    assert lead.post(url, json=body | {"fix_draft_id": code["id"]}).status_code == 404
    assert lead.post(url, json=body).status_code == 400


def test_drafts_of_other_peoples_stories_are_hidden(lead, admin_token):
    url = "/stories/KAN-1/drafts"
    lead.post(url, json={"track": "code", "interface_skeleton": INTERFACE})
    admin = auth_header(admin_token)  # never synced this story
    assert lead.get(url, headers=admin).status_code == 404
    body = {"track": "code", "interface_skeleton": INTERFACE}
    assert lead.post(url, json=body, headers=admin).status_code == 404


def test_model_failures_are_reported_and_not_saved(lead, model, db):
    model.answer = "```python\n```"
    body = {"track": "code", "interface_skeleton": INTERFACE}
    response = lead.post("/stories/KAN-1/drafts", json=body)
    assert response.status_code == 502
    assert db["drafts"].count_documents({}) == 0


def test_story_without_criteria_is_refused(lead, model):
    app.dependency_overrides[get_story_fetcher] = lambda: lambda *_: [
        Story(key="KAN-1", title="Empty")
    ]
    lead.post("/stories/sync", json={"project_key": "KAN"})
    body = {"track": "code", "interface_skeleton": INTERFACE}
    assert lead.post("/stories/KAN-1/drafts", json=body).status_code == 409
    assert model.calls == []


def test_missing_model_b_url_is_a_clear_error(lead):
    settings = dataclasses.replace(get_settings(), model_b_url="")
    app.dependency_overrides[get_settings] = lambda: settings
    body = {"track": "code", "interface_skeleton": INTERFACE}
    response = lead.post("/stories/KAN-1/drafts", json=body)
    assert response.status_code == 503
    assert "MODEL_B_URL" in response.json()["detail"]


# -- sign-in from the front end -------------------------------------------- #
def test_sign_in_returns_to_the_front_end_and_nowhere_else(client, atlassian):
    atlassian.add_user("lead", "acc-lead", "lead@example.com")
    front_end = get_settings().frontend_url
    login = client.get(
        "/auth/atlassian/login", params={"next": front_end}, follow_redirects=False
    )
    state = login.headers["location"].split("state=")[1]
    back = client.get(
        "/auth/atlassian/callback",
        params={"code": "lead", "state": state},
        follow_redirects=False,
    )
    assert (back.status_code, back.headers["location"]) == (303, front_end)
    for bad in ("https://evil.example", front_end + ".evil.example", front_end + "@evil.example"):
        refused = client.get("/auth/atlassian/login", params={"next": bad}, follow_redirects=False)
        assert refused.status_code == 400

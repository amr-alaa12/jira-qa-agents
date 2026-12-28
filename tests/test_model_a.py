"""Model A next to Model B, over real HTTP. Only the neural networks are replaced."""

from __future__ import annotations

import dataclasses
import json
import threading
import time
from contextlib import contextmanager

import pytest
import uvicorn

from ai_models import server
from ai_models.prompts import SYSTEM_GEN
from backend.api.stories import get_story_fetcher
from backend.main import app
from backend.pipeline import get_parts, model_generator, part_names
from backend.settings import Settings, get_settings
from tests.conftest import auth_header
from tests.test_designer import FakeReviewer, FakeSandbox, FakeTriage
from tests.test_model_b import INTERFACE, STORY, FakeModel

KEYS = {"model_a": "test-model-a-key", "model_b": "test-model-b-key"}
BODY = {"track": "code", "interface_skeleton": INTERFACE}
DRAFTS = "/stories/KAN-1/drafts"


@contextmanager
def running(name, monkeypatch):
    """The real server of one model on a real port, with a fake model in it."""
    monkeypatch.setenv(f"{name.upper()}_API_KEY", KEYS[name])
    server_app = getattr(server, name)
    model = server_app.state.model = FakeModel()
    model.answer = f"```python\nwritten_by = '{name}'\n```"
    running_server = uvicorn.Server(uvicorn.Config(server_app, port=0, log_level="error"))
    thread = threading.Thread(target=running_server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not running_server.started:
        assert time.monotonic() < deadline, "the server did not start"
        time.sleep(0.01)
    port = running_server.servers[0].sockets[0].getsockname()[1]
    try:
        yield f"http://127.0.0.1:{port}", model
    finally:
        running_server.should_exit = True
        thread.join(timeout=10)
        server_app.state.model = None


@pytest.fixture
def models(monkeypatch, tmp_path):
    monkeypatch.setattr("backend.model_gateway.DEFAULT_LOG_PATH", tmp_path / "calls.jsonl")
    with running("model_a", monkeypatch) as a, running("model_b", monkeypatch) as b:
        yield {"A": a, "B": b}


def use(models, names="AB"):
    """Connect these models through the settings."""
    changes = {}
    for name in names:
        changes[f"model_{name.lower()}_url"] = models[name][0]
        changes[f"model_{name.lower()}_api_key"] = KEYS[f"model_{name.lower()}"]
    settings = dataclasses.replace(get_settings(), **changes)
    app.dependency_overrides[get_settings] = lambda: settings
    return settings


@pytest.fixture
def lead(client, lead_token):
    app.dependency_overrides[get_story_fetcher] = lambda: lambda *_: [STORY]
    client.headers.update(auth_header(lead_token))
    client.post("/stories/sync", json={"project_key": "KAN"})
    return client


# -- drafts ---------------------------------------------------------------- #
def test_each_model_writes_its_own_draft(lead, models):
    use(models)
    a = lead.post(DRAFTS, json=BODY | {"model": "A"})
    b = lead.post(DRAFTS, json=BODY)  # no model: Model B, as before
    assert (a.status_code, b.status_code) == (201, 201), a.text + b.text
    assert (a.json()["model"], a.json()["content"]) == ("A", "written_by = 'model_a'")
    assert (b.json()["model"], b.json()["content"]) == ("B", "written_by = 'model_b'")
    messages, _ = models["A"][1].calls[0]
    assert messages[0] == {"role": "system", "content": SYSTEM_GEN}
    assert messages == models["B"][1].calls[0][0]  # the same prompt for both


def test_model_a_fixes_its_draft(lead, models):
    use(models)
    first = lead.post(DRAFTS, json=BODY | {"model": "A"}).json()
    fix = BODY | {"model": "A", "fix_draft_id": first["id"], "feedback": "assert 1 == 2"}
    assert lead.post(DRAFTS, json=fix).json()["fixed_from"] == first["id"]
    prompt = models["A"][1].calls[1][0][1]["content"]
    assert "CURRENT solution.py\nwritten_by = 'model_a'" in prompt and "assert 1 == 2" in prompt


@pytest.mark.parametrize(("connected", "missing"), [("B", "A"), ("A", "B")])
def test_the_other_model_does_not_step_in(lead, models, connected, missing):
    use(models, connected)
    refused = lead.post(DRAFTS, json=BODY | {"model": missing})
    assert refused.status_code == 503
    assert f"MODEL_{missing}_URL" in refused.json()["detail"]
    assert models[connected][1].calls == []


def test_an_unknown_model_is_refused(lead, models):
    use(models)
    assert lead.post(DRAFTS, json=BODY | {"model": "C"}).status_code == 422


# -- connections ----------------------------------------------------------- #
def test_model_a_is_connected_in_the_app(client, admin_token, models, db):
    client.headers.update(auth_header(admin_token))
    url, key = models["A"][0], KEYS["model_a"]
    wrong_server = client.put(
        "/connections/model-a", json={"url": models["B"][0], "api_key": KEYS["model_b"]}
    )
    assert wrong_server.status_code == 400 and "Model A's server" in wrong_server.json()["detail"]

    assert client.put("/connections/model-a", json={"url": url, "api_key": key}).status_code == 204
    state = client.get("/connections").json()
    assert (state["model_a_ready"], state["model_a_saved"]) == (True, True)
    assert (state["model_b_ready"], state["model_b_saved"]) == (False, False)
    assert [part["name"] for part in state["parts"]][:2] == [
        "Test generator (Model A)",
        "Code generator (Model A)",
    ]
    assert key not in str(list(db["connections"].find())) + str(state)

    assert client.delete("/connections/model-a").status_code == 204
    assert client.get("/connections").json()["model_a_saved"] is False


def test_model_b_at_the_address_of_model_a_is_not_model_a(client, admin_token, models):
    settings = dataclasses.replace(get_settings(), model_a_url=models["B"][0])
    app.dependency_overrides[get_settings] = lambda: settings
    state = client.get("/connections", headers=auth_header(admin_token)).json()
    assert state["model_a_ready"] is False


def test_only_admins_connect_model_a(client, lead_token):
    lead = auth_header(lead_token)
    body = {"url": "https://example.com", "api_key": "x"}
    assert client.put("/connections/model-a", json=body, headers=lead).status_code == 403
    assert client.delete("/connections/model-a", headers=lead).status_code == 403


def test_the_front_end_finds_model_a(client):
    """frontend/src/parts.js reads these to turn the screens of Model A on."""
    api = client.get("/openapi.json").json()
    assert "put" in api["paths"]["/connections/model-a"]
    assert "model" in api["components"]["schemas"]["DraftRequest"]["properties"]


# -- runs ------------------------------------------------------------------ #
@pytest.mark.parametrize("names", ["AB", "A", "B"])
def test_a_run_uses_every_connected_model(lead, models, names):
    settings = use(models, names)
    real = get_parts(settings)
    parts = dataclasses.replace(
        real, reviewer=FakeReviewer(), sandbox=FakeSandbox(), triage=FakeTriage()
    )
    app.dependency_overrides[get_parts] = lambda: parts
    started = lead.post("/stories/KAN-1/runs", json={"interface_skeleton": INTERFACE})
    assert started.status_code == 202, started.text
    run = lead.get(f"/runs/{started.json()['run_id']}").json()
    assert run["status"] == "awaiting_approval"
    written = {(item["track"], item["model"]) for item in run["candidates"]}
    assert written == {(track, name) for track in ("tests", "code") for name in names}


def test_no_model_means_no_generator():
    assert model_generator(Settings()) is None
    assert part_names(get_parts(Settings()))["Code generator (Models A and B)"] is None


# -- loading --------------------------------------------------------------- #
def test_the_files_of_another_model_are_refused(tmp_path):
    writers = pytest.importorskip("ai_models.writers", exc_type=ImportError)
    (tmp_path / "adapter_model.safetensors").write_bytes(b"")
    config = tmp_path / "adapter_config.json"
    config.write_text(json.dumps({"base_model_name_or_path": writers.MODEL_B.base}))
    writers.check_files(writers.MODEL_B, tmp_path)
    with pytest.raises(ValueError, match="not Model A"):
        writers.check_files(writers.MODEL_A, tmp_path)

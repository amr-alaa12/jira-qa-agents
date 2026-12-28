"""Integration tests: no GPU, paid API or Jira access required."""
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from ai_models.model_c import ModelC, check_files
from ai_models.model_c_server import app
from ai_models.prompts import review_prompt
from backend.designer import AgentError
from backend.model_c_reviewer import model_c, RemoteReviewer
from backend.pipeline import get_parts
from backend.schemas import GeneratedOutput, Story
from backend.settings import Settings

KEY = "x" * 40
STORY = Story(key="KAN-1", title="Shipping", description="As a shopper, I want shipping.",
              acceptance_criteria=["AC1: Below 5 kg costs 5.", "At 5 kg costs 12."])
REQ = "As a shopper, I want shipping.\nAC1: Below 5 kg costs 5.\nAC2: At 5 kg costs 12."
ARTIFACT = "def shipping_fee(weight):\n    return 5"


def candidate(track="code", content=ARTIFACT):
    return GeneratedOutput(story_key=STORY.key, model="B", track=track, content=content, version=2)


def test_original_review_scoring_and_prompt():
    reviewer = ModelC.__new__(ModelC)
    reviewer.threshold = .8
    prompts = []
    reviewer._probabilities = lambda prompt: (prompts.append(prompt) or [.05, .20, .75])
    result = reviewer.review("CODE", REQ, ARTIFACT + "\n# comment")
    assert result == dict(score=.85, verdict="met", passed=True,
                          probabilities=[.05, .2, .75], note="")
    assert prompts == [review_prompt(REQ, "CODE", ARTIFACT)]
    result = reviewer.review("TEST", REQ, "def bad(")
    assert result["score"] == 0 and not result["passed"] and len(prompts) == 1


@pytest.mark.parametrize("url,key", [
    ("", KEY), ("http://example.com", KEY), ("https://foo.test/a", KEY),
    ("https://foo.test", ""), ("https://user@foo.test", KEY),
    ("https://foo.test?x=1", KEY),
])
def test_connection_rejects_invalid_settings(url, key):
    assert model_c(url, key) is None


def test_settings_register_reviewer():
    assert get_parts(Settings()).reviewer is None
    assert isinstance(get_parts(Settings(model_c_url="http://localhost:8120",
                                         model_c_api_key=KEY)).reviewer, RemoteReviewer)


@pytest.mark.parametrize("track,expected", [("code", "CODE"), ("tests", "TEST")])
def test_backend_remote_score(monkeypatch, track, expected):
    def post(url, **kwargs):
        assert url == "https://review.example/v1/review"
        assert kwargs["headers"] == {"Authorization": f"Bearer {KEY}"}
        assert kwargs["follow_redirects"] is False
        assert kwargs["json"] == {
            "track": expected,
            "requirement": REQ + "\n\nInterface in solution.py: def shipping_fee(weight):",
            "artifact": ARTIFACT,
        }
        return httpx.Response(200, request=httpx.Request("POST", url),
                              json={"score": .85, "verdict": "met", "probabilities": [.05, .2, .75]})
    monkeypatch.setattr(httpx, "post", post)
    score = model_c("https://review.example", KEY).score(
        STORY, candidate(track), interface_skeleton="def shipping_fee(weight):"
    )
    assert (score.story_key, score.track, score.model, score.version, score.score) == (
        STORY.key, track, "B", 2, .85
    )


@pytest.mark.parametrize("status,body", [
    (401, {}), (503, {}), (200, {"score": 2, "verdict": "met", "probabilities": [0,0,1]}),
    (200, {"score": .95, "verdict": "met", "probabilities": [1,0,0]}),
    (200, {"score": .85, "verdict": "invented", "probabilities": [.05,.2,.75]}),
])
def test_bad_worker_response_escalates(monkeypatch, status, body):
    monkeypatch.setattr(httpx, "post", lambda url, **kw: httpx.Response(
        status, request=httpx.Request("POST", url), json=body))
    with pytest.raises(AgentError, match="Model C unavailable"):
        model_c("https://review.example", KEY).score(STORY, candidate())


def test_worker_authentication_and_response(monkeypatch):
    import ai_models.model_c_server as server
    calls = []
    def review(track, requirement, artifact):
        calls.append((track, requirement, artifact))
        return dict(score=.85, verdict="met", passed=True, probabilities=[.05,.2,.75], note="")
    monkeypatch.setenv("MODEL_C_API_KEY", KEY)
    monkeypatch.setattr(server, "ModelC", lambda **kwargs: SimpleNamespace(review=review))
    with TestClient(app) as client:
        assert client.get("/health").status_code == 401
        headers = {"Authorization": f"Bearer {KEY}"}
        assert client.get("/health", headers=headers).json() == {"status":"ok", "model":"model_c"}
        req = {"track":"CODE", "requirement":REQ, "artifact":ARTIFACT}
        assert client.post("/v1/review", json=req).status_code == 401
        assert client.post("/v1/review", json=req, headers=headers).json()["score"] == .85
        assert calls[-1] == ("CODE", REQ, ARTIFACT)
        assert len(calls) == 2
        assert client.post("/v1/review", headers=headers, json={**req, "track": "INVALID"}).status_code == 422


def test_checkpoint_directory_guard(tmp_path):
    with pytest.raises(FileNotFoundError):
        check_files(tmp_path)


@pytest.mark.skipif(not __import__("os").environ.get("MODEL_C_TEST_PATH"),
                    reason="requires real Model C weights and worker dependencies")
def test_real_checkpoint():
    import os
    worker = ModelC(Path(os.environ["MODEL_C_TEST_PATH"]),
                    allow_cpu=os.environ.get("MODEL_C_ALLOW_CPU") == "1")
    result = worker.review("CODE", REQ, ARTIFACT)
    assert 0 <= result["score"] <= 1
    assert abs(sum(result["probabilities"]) - 1) <= .002

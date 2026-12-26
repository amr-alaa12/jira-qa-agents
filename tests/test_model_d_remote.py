"""Exercise the HTTP boundary without downloading weights or contacting Colab."""

import httpx
import pytest
from fastapi.testclient import TestClient

from ai_models.model_d_server import app
from backend.designer import AgentError
from backend.pipeline import get_parts
from backend.schemas import Failure, RunResult, Story
from backend.settings import Settings
from backend.triage_agent import RemoteTriageAgent

KEY = "test-only-" + "x" * 32


def classify(agent):
    failure = Failure(test_name="test_limit", message="assert 4 == 5")
    story = Story(key="ABC-1", title="Limit", acceptance_criteria=["Check limit"])
    result = RunResult(
        story_key=story.key, run_number=1, passed=False, failures=[failure]
    )
    return agent.classify(
        story, failure, "assert limit() == 5", "def limit(): return 4", [result]
    )


@pytest.mark.parametrize(
    "label,track",
    [
        ("CODE_BUG", "code"),
        ("TEST_CASE_ISSUE", "tests"),
        ("FLAKY", None),
        ("ENVIRONMENT", None),
    ],
)
def test_authenticated_remote(monkeypatch, label, track):
    monkeypatch.setenv("MODEL_D_API_KEY", KEY)
    monkeypatch.setattr(
        "ai_models.model_d_server.ModelD.predict", lambda self, text: (label, 0.7)
    )
    settings = Settings(
        model_d_path="unused", model_d_url="https://model.example", model_d_api_key=KEY
    )
    agent = get_parts(settings).triage
    assert isinstance(agent, RemoteTriageAgent)
    with TestClient(app) as client:
        assert client.get("/health").status_code == 401
        assert (
            client.post(
                "/v1/triage",
                json={"text": "example"},
                headers={"Authorization": "Bearer wrong"},
            ).status_code
            == 401
        )

        def send(url, **kwargs):
            assert url == "https://model.example/v1/triage"
            assert "Check limit" in kwargs["json"]["text"]
            assert kwargs["follow_redirects"] is False
            return client.post(
                "/v1/triage", json=kwargs["json"], headers=kwargs["headers"]
            )

        monkeypatch.setattr(httpx, "post", send)
        result = classify(agent)
        assert result.category == label.lower()
        assert result.culprit_track == track
        assert result.needs_human and not result.provisional


def test_missing_key(monkeypatch):
    monkeypatch.delenv("MODEL_D_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="MODEL_D_API_KEY"), TestClient(app):
        pass


@pytest.mark.parametrize(
    "url,key",
    [
        ("http://public.example", KEY),
        ("https://example.com", ""),
        ("https://user@host.example", KEY),
    ],
)
def test_invalid_config(url, key):
    assert get_parts(Settings(model_d_url=url, model_d_api_key=key)).triage is None


@pytest.mark.parametrize(
    "status,data",
    [
        (401, {}),
        (302, {}),
        (200, {"label": "UNKNOWN", "confidence": 0.99}),
        (200, {"label": "FLAKY", "confidence": 1.5}),
    ],
)
def test_bad_response_stops_pipeline(monkeypatch, status, data):
    def send(url, **kwargs):
        return httpx.Response(status, json=data, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", send)
    with pytest.raises(AgentError, match="Model D unavailable"):
        classify(RemoteTriageAgent("https://model.example", KEY))

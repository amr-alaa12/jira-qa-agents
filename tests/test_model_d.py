import os
from pathlib import Path

import pytest

from backend import artifacts
from backend.pipeline import get_parts
from backend.schemas import Failure, RunResult, Story
from backend.settings import Settings
from backend.triage_agent import TriageAgent, model_d
from tests.test_designer import FakeSandbox, World


def test_unconfigured_and_missing_checkpoint(tmp_path):
    assert get_parts(Settings()).triage is None
    assert model_d(str(tmp_path)) is None


@pytest.mark.parametrize(
    "label,confidence,status,tracks,retries,provisional",
    [
        ("CODE_BUG", 0.80, "awaiting_approval", ["code"], 0, False),
        ("TEST_CASE_ISSUE", 0.99, "awaiting_approval", ["tests"], 0, False),
        ("ENVIRONMENT", 0.91, "awaiting_approval", [], 1, False),
        ("FLAKY", 0.99, "escalated", [], 0, False),
        ("CODE_BUG", 0.79, "escalated", [], 0, False),
        ("TEST_CASE_ISSUE", 0.49, "escalated", [], 0, True),
    ],
)
def test_designer_routing(
    db, monkeypatch, tmp_path, label, confidence, status, tracks, retries, provisional
):
    monkeypatch.setattr(artifacts, "ARTIFACTS_DIR", tmp_path)
    agent = TriageAgent(tmp_path)
    monkeypatch.setattr(agent, "_predict", lambda text: (label, confidence))
    sandbox = FakeSandbox(
        lambda tests, code, n: "failure" if len(sandbox.calls) == 1 else None
    )
    run = World(db, sandbox=sandbox, triage=agent).run()
    assert run.status == status
    assert run.healed_tracks == tracks
    assert run.reruns_used == retries
    verdict = run.triage_results[0]
    assert verdict.category == label.lower()
    assert verdict.provisional is provisional
    assert verdict.needs_human == (confidence < 0.8)
    if retries:
        assert sandbox.calls[0] == sandbox.calls[1]


def test_focus_on_requested_failure(monkeypatch, tmp_path):
    texts = []
    agent = TriageAgent(tmp_path)

    def predict(text):
        texts.append(text)
        return "CODE_BUG", 0.95

    monkeypatch.setattr(agent, "_predict", predict)
    story = Story(key="S-1", title="Shipping", acceptance_criteria=["Weight limit"])
    failures = [Failure(test_name=name, message=name) for name in ("first", "second")]
    runs = [
        RunResult(story_key=story.key, run_number=i, passed=False, failures=[f])
        for i, f in enumerate(failures, 1)
    ]
    agent.classify(story, failures[1], "", "", runs)
    assert "LOG\nsecond" in texts[0] and "Weight limit" in texts[0]
    assert "run 1: FAILED" in texts[0] and "run 2: FAILED" in texts[0]


@pytest.mark.skipif(
    not os.environ.get("MODEL_D_TEST_PATH"), reason="requires local Model D weights"
)
def test_real_checkpoint():
    path = Path(os.environ["MODEL_D_TEST_PATH"]).resolve()
    agent = get_parts(Settings(model_d_path=str(path))).triage
    assert agent is not None
    story = Story(
        key="DEMO",
        title="Carts under 5 kg cost $5 shipping. Carts from 5 kg to 20 kg cost $12.",
    )
    code = "def shipping_fee(weight_kg):\n    if weight_kg <= 5:\n        return 5\n    if weight_kg <= 20:\n        return 12\n    return 0\n"
    tests = "from solution import shipping_fee\n\ndef test_exactly_five_kg():\n    assert shipping_fee(5.0) == 12\n"
    log = "=== FAILURES ===\ntest_solution.py:4: in test_exactly_five_kg\n    assert shipping_fee(5.0) == 12\nE   assert 5 == 12\nE    +  where 5 = shipping_fee(5.0)\nFAILED test_solution.py::test_exactly_five_kg - assert 5 == 12"

    f = Failure(test_name="test_exactly_five_kg", traceback=log)
    runs = [
        RunResult(story_key=story.key, run_number=i, passed=False, failures=[f])
        for i in range(1, 4)
    ]
    verdict = agent.classify(story, f, tests, code, runs)
    assert verdict.category == "code_bug" and verdict.culprit_track == "code"
    assert verdict.confidence == pytest.approx(0.864, abs=0.01)

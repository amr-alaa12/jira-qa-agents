"""
Unit tests for backend/model_gateway.py (Task 4 - Ahmed).
Covers: MockProvider, retry with exponential backoff, and JSONL logging.
"""

import json
from pathlib import Path

import pytest

from backend.model_gateway import (
    BaseProvider,
    MockProvider,
    ModelGateway,
    ModelRequest,
    ModelResponse,
    build_default_gateway,
)


class FlakyProvider(BaseProvider):
    """Fails a fixed number of times before succeeding."""

    def __init__(self, fail_times: int = 2, final_text: str = "ok"):
        self.fail_times = fail_times
        self.final_text = final_text
        self.calls = 0

    def call(self, request: ModelRequest) -> ModelResponse:
        self.calls += 1
        if self.calls <= self.fail_times:
            raise ConnectionError(f"Transient failure #{self.calls}")
        return ModelResponse(
            model_name=request.model_name,
            text=self.final_text,
            tokens_in=5,
            tokens_out=2,
            seconds=0.01,
            cost=0.0,
        )


def test_mock_provider_and_logging(tmp_path: Path):
    log_file = tmp_path / "model_calls.jsonl"
    gw = ModelGateway(log_path=log_file)
    gw.register("A", MockProvider(fixed_text="def add(a, b): return a + b"))

    resp = gw.generate(ModelRequest(model_name="A", prompt="Write add()", max_tokens=128))
    assert resp.model_name == "A"
    assert resp.text == "def add(a, b): return a + b"
    assert resp.tokens_in > 0
    assert resp.tokens_out > 0

    lines = log_file.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    entry = json.loads(lines[0])
    assert entry["model"] == "A"
    assert entry["attempts"] == 1
    assert entry["error"] is None


def test_retry_succeeds_after_transient_failures(tmp_path: Path):
    log_file = tmp_path / "model_calls.jsonl"
    gw = ModelGateway(log_path=log_file, max_retries=3, base_delay_seconds=0.01)
    flaky = FlakyProvider(fail_times=2, final_text="recovered")
    gw.register("B", flaky)

    resp = gw.generate(ModelRequest(model_name="B", prompt="test retry", max_tokens=64))
    assert resp.text == "recovered"
    assert flaky.calls == 3

    entry = json.loads(log_file.read_text(encoding="utf-8").strip())
    assert entry["attempts"] == 3
    assert entry["error"] is None


def test_retry_exhausted_logs_error_and_raises(tmp_path: Path):
    log_file = tmp_path / "model_calls.jsonl"
    gw = ModelGateway(log_path=log_file, max_retries=2, base_delay_seconds=0.01)
    gw.register("C", FlakyProvider(fail_times=5))

    with pytest.raises(RuntimeError, match="failed for 'C' after 2 attempts"):
        gw.generate(ModelRequest(model_name="C", prompt="always fail", max_tokens=64))

    entry = json.loads(log_file.read_text(encoding="utf-8").strip())
    assert entry["attempts"] == 2
    assert "Transient failure" in entry["error"]


def test_default_gateway_registers_all_roles():
    gw = build_default_gateway(use_mocks=True)
    for role in ("A", "B", "C", "D"):
        assert role in gw.providers
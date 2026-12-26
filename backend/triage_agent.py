"""Local or remote adapter for the team's four-class ModernBERT checkpoint."""

from functools import lru_cache
from importlib.util import find_spec
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, Field

from ai_models.model_d import ModelD
from backend.designer import AgentError
from backend.schemas import Failure, RunResult, Story, TriageResult
from backend.settings import ROOT_DIR
from backend.triage_input import LABELS, build

REASONS = {
    "CODE_BUG": "Check the implementation against the acceptance criteria.",
    "TEST_CASE_ISSUE": "Check the test setup and expected behavior against the criteria.",
    "FLAKY": "Inconsistent outcomes. Model D cannot identify the responsible track.",
    "ENVIRONMENT": "Sandbox infrastructure failure. Retry the same files.",
}


@lru_cache(maxsize=1)
def model_d(path: str, url: str = "", key: str = ""):
    """An unconfigured worker still starts without the optional ML dependencies."""
    if url:
        try:
            parsed = urlsplit(url)
            local = parsed.hostname in {"localhost", "127.0.0.1", "::1"}
            if (
                not key
                or not parsed.hostname
                or parsed.username is not None
                or parsed.query
                or parsed.fragment
                or parsed.path not in ("", "/")
                or not (parsed.scheme == "https" or (local and parsed.scheme == "http"))
            ):
                return None
            return RemoteTriageAgent(url.rstrip("/"), key)
        except ValueError:
            return None
    if not path:
        return None
    if find_spec("torch") is None or find_spec("transformers") is None:
        return None
    folder = ROOT_DIR / path
    required = (
        "config.json",
        "model.safetensors",
        "tokenizer.json",
        "tokenizer_config.json",
    )
    if not all((folder / name).is_file() for name in required):
        return None
    return TriageAgent(folder)


class TriageAgent:
    def __init__(self, folder: Path):
        self._local = ModelD(folder)

    def _predict(self, text: str):
        return self._local.predict(text)

    def classify(
        self,
        story: Story,
        failure: Failure,
        tests: str,
        code: str,
        run_results: list[RunResult],
    ) -> TriageResult:
        # Use captured evidence, never read paths supplied by the candidate.
        # Keep the chronological summary but focus LOG on the failure being classified.
        runs = []
        for result in run_results:
            log = "\n".join(
                dict.fromkeys(f.traceback or f.message for f in result.failures)
            )
            runs.append((result.passed, log))
        requirement = "\n".join(
            filter(None, [*story.acceptance_criteria, story.title, story.description])
        )
        try:
            label, confidence = self._predict(
                build(
                    requirement,
                    code,
                    tests,
                    runs,
                    focus_log=failure.traceback or failure.message,
                )
            )
        except AgentError:
            raise
        except Exception as exc:
            raise AgentError(
                "Model D inference failed. Check the configured worker and dependencies."
            ) from exc
        return TriageResult(
            failure=failure,
            category=label.lower(),
            confidence=confidence,
            culprit_track={"CODE_BUG": "code", "TEST_CASE_ISSUE": "tests"}.get(label),
            reason=REASONS[label],
            needs_human=confidence < 0.80,
        )


class Prediction(BaseModel):
    label: str
    confidence: float = Field(strict=True, ge=0, le=1, allow_inf_nan=False)


class RemoteTriageAgent(TriageAgent):
    def __init__(self, url: str, key: str):
        self._endpoint = url + "/v1/triage"
        self._key = key

    def _predict(self, text: str):
        try:
            response = httpx.post(
                self._endpoint,
                headers={"Authorization": f"Bearer {self._key}"},
                json={"text": text},
                timeout=60,
                follow_redirects=False,
            )
            response.raise_for_status()
            prediction = Prediction.model_validate_json(response.content)
            if prediction.label not in LABELS:
                raise ValueError("Unknown label")
            return prediction.label, prediction.confidence
        except (httpx.HTTPError, ValueError):
            raise AgentError(
                "Model D unavailable or invalid response. Check the Colab session, URL and API key."
            ) from None

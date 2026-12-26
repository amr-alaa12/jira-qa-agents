"""Offline adapter for the team's four-class ModernBERT checkpoint."""

from functools import lru_cache
from importlib.util import find_spec
from pathlib import Path
from threading import Lock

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
def model_d(path: str):
    """An unconfigured worker still starts without the optional ML dependencies."""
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
        self.folder = folder
        self._lock = Lock()
        self._model = None

    def _predict(self, text: str):
        import torch
        from transformers import AutoModelForSequenceClassification, AutoTokenizer

        with self._lock, torch.inference_mode():
            if self._model is None:
                self._tokenizer = AutoTokenizer.from_pretrained(
                    self.folder, local_files_only=True
                )
                model = AutoModelForSequenceClassification.from_pretrained(
                    self.folder, local_files_only=True, use_safetensors=True
                )
                if model.config.id2label != dict(enumerate(LABELS)):
                    raise AgentError("Unexpected Model D label mapping.")
                self._model = model.eval()
            inputs = self._tokenizer(
                text, truncation=True, max_length=1024, return_tensors="pt"
            )
            inputs.pop("token_type_ids", None)
            scores = self._model(**inputs).logits.float().softmax(-1)[0]
            confidence = scores.max().item()
            if not 0 <= confidence <= 1:
                raise AgentError("Model D returned invalid probabilities.")
            return LABELS[scores.argmax().item()], confidence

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
                "Model D inference failed. Check the local checkpoint and dependencies."
            ) from exc
        return TriageResult(
            failure=failure,
            category=label.lower(),
            confidence=confidence,
            culprit_track={"CODE_BUG": "code", "TEST_CASE_ISSUE": "tests"}.get(label),
            reason=REASONS[label],
            needs_human=confidence < 0.80,
        )

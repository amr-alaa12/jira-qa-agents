"""Shared ModernBERT inference for local and Colab workers."""

from pathlib import Path
from threading import Lock

from backend.triage_input import LABELS


class ModelD:
    def __init__(self, folder: Path):
        self.folder = folder
        self._lock = Lock()
        self._model = None

    def predict(self, text: str) -> tuple[str, float]:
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
                    raise ValueError("Unexpected Model D label mapping.")
                self._device = "cuda" if torch.cuda.is_available() else "cpu"
                self._model = model.to(self._device).eval()
            inputs = self._tokenizer(
                text, truncation=True, max_length=1024, return_tensors="pt"
            )
            inputs.pop("token_type_ids", None)
            scores = (
                self._model(**inputs.to(self._device)).logits.float().softmax(-1)[0]
            )
            confidence = scores.max().item()
            if not 0 <= confidence <= 1:
                raise ValueError("Model D returned invalid probabilities.")
            return LABELS[scores.argmax().item()], confidence

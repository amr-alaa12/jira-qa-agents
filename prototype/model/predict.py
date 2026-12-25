"""Predicts a requirement's category with the model that train_and_predict.py saved.

Plain Python, so the backend can use it without installing scikit-learn.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path

MODEL_PATH = Path(__file__).resolve().parent / "model.json"
_WORD = re.compile(r"\b\w\w+\b")  # what TfidfVectorizer counts as a word


@lru_cache
def _model() -> dict:
    return json.loads(MODEL_PATH.read_text(encoding="utf-8"))


def predict_category(sentence: str) -> tuple[str, float]:
    """The most likely category and its probability."""
    model = _model()
    words = Counter(word for word in _WORD.findall(sentence.lower()) if word in model["words"])
    weights = {word: count * model["words"][word]["idf"] for word, count in words.items()}
    length = math.sqrt(sum(weight**2 for weight in weights.values())) or 1.0
    scores = list(model["intercepts"])
    for word, weight in weights.items():
        for index, coefficient in enumerate(model["words"][word]["coefficients"]):
            scores[index] += coefficient * weight / length
    highest = max(scores)
    odds = [math.exp(score - highest) for score in scores]
    best = scores.index(highest)
    return model["categories"][best], round(odds[best] / sum(odds), 2)

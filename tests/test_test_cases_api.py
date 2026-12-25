"""The prototype's test case generator, behind the API."""

from __future__ import annotations

import csv
import warnings
from pathlib import Path

import joblib
import pytest
from sklearn.exceptions import InconsistentVersionWarning

from backend.api.stories import get_story_fetcher
from backend.main import app
from backend.schemas import Story
from prototype.model.predict import predict_category
from tests.conftest import auth_header

PROTOTYPE = Path(__file__).resolve().parent.parent / "prototype"


@pytest.fixture
def synced(client, lead_token) -> dict[str, str]:
    stories = [
        Story(key="KAN-1", title="Sign in", acceptance_criteria=["Invalid emails are rejected"]),
        Story(key="KAN-2", title="Empty"),
    ]
    app.dependency_overrides[get_story_fetcher] = lambda: lambda *_: stories
    headers = auth_header(lead_token)
    assert client.post("/stories/sync", json={"project_key": "KAN"}, headers=headers).is_success
    return headers


def test_a_story_gets_test_cases(client, synced):
    response = client.post("/stories/KAN-1/test-cases", headers=synced)
    assert response.status_code == 200
    cases = response.json()
    assert cases
    assert all(case["title"] and case["steps"] and case["expected"] for case in cases)


def test_a_story_without_criteria_is_refused(client, synced):
    assert client.post("/stories/KAN-2/test-cases", headers=synced).status_code == 409


def test_only_my_own_stories(client, synced):
    assert client.post("/stories/KAN-9/test-cases", headers=synced).status_code == 404
    client.cookies.clear()
    assert client.post("/stories/KAN-1/test-cases").status_code == 401


def test_the_exported_model_predicts_like_the_trained_one():
    with warnings.catch_warnings():
        warnings.simplefilter("error", InconsistentVersionWarning)
        try:
            trained = joblib.load(PROTOTYPE / "model" / "model.pkl")
        except InconsistentVersionWarning:  # for example, on Python 3.10
            pytest.skip("model.pkl was saved by another scikit-learn version")
    with (PROTOTYPE / "data" / "requirements.csv").open(encoding="utf-8") as file:
        texts = [row["text"] for row in csv.DictReader(file)] + ["", "zzz unknown"]
    for text, name, odds in zip(texts, trained.predict(texts), trained.predict_proba(texts)):
        category, confidence = predict_category(text)
        assert category == name
        assert confidence == pytest.approx(max(odds), abs=0.006)

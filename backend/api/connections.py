"""Connections API: which parts of the pipeline work, and where Models A and B
run.

Their addresses can change when they start on Colab. An administrator can save
the new one here, which needs no redeploy. It replaces MODEL_A_URL and
MODEL_A_API_KEY (or MODEL_B_URL and MODEL_B_API_KEY).
"""

from __future__ import annotations

from typing import Annotated
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field, SecretStr, StringConstraints, field_validator

from backend.auth import AdminUser, CurrentUser
from backend.pipeline import (
    ConnectedSettings,
    ModelConnectionsDep,
    PartsDep,
    model_address,
    part_names,
)
from backend.repositories import ModelConnectionRepository
from backend.schemas import ModelName
from backend.settings import Settings

router = APIRouter(prefix="/connections", tags=["connections"])
LOCAL_HOSTS = ("localhost", "127.0.0.1")


class PartState(BaseModel):
    name: str
    connected: bool


class Connections(BaseModel):
    model_a_ready: bool = Field(description="Model A's server answers now.")
    model_a_saved: bool = Field(description="Its address was saved here, not in the environment.")
    model_b_ready: bool = Field(description="Model B's server answers now.")
    model_b_saved: bool = Field(description="Its address was saved here, not in the environment.")
    parts: list[PartState] = Field(description="What a run needs.")


class ModelAddress(BaseModel):
    url: Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)]
    api_key: SecretStr = Field(min_length=1, max_length=300)

    @field_validator("url")
    @classmethod
    def _safe(cls, value: str) -> str:
        parts = urlsplit(value)
        local = parts.scheme == "http" and parts.hostname in LOCAL_HOSTS
        if not parts.hostname or not (parts.scheme == "https" or local):
            raise ValueError("The address must start with https://.")
        if parts.username or parts.query or parts.fragment:
            raise ValueError("Enter only the address, for example https://name.trycloudflare.com.")
        return value.rstrip("/")


@router.get("", response_model=Connections, summary="What is connected")
def read_connections(
    _: CurrentUser, settings: ConnectedSettings, saved: ModelConnectionsDep, parts: PartsDep
) -> Connections:
    return Connections(
        model_a_ready=_answers(settings, "A"),
        model_a_saved=saved["A"].exists(),
        model_b_ready=_answers(settings, "B"),
        model_b_saved=saved["B"].exists(),
        parts=[
            PartState(name=name, connected=part is not None)
            for name, part in part_names(parts).items()
        ],
    )


# One path for each model: the front end looks for them in openapi.json.
@router.put("/model-a", status_code=status.HTTP_204_NO_CONTENT, summary="Connect Model A (admin)")
def connect_model_a(body: ModelAddress, _: AdminUser, saved: ModelConnectionsDep) -> None:
    _connect("A", body, saved["A"])


@router.put("/model-b", status_code=status.HTTP_204_NO_CONTENT, summary="Connect Model B (admin)")
def connect_model_b(body: ModelAddress, _: AdminUser, saved: ModelConnectionsDep) -> None:
    _connect("B", body, saved["B"])


@router.delete("/model-a", status_code=status.HTTP_204_NO_CONTENT, summary="Forget A (admin)")
def disconnect_model_a(_: AdminUser, saved: ModelConnectionsDep) -> None:
    saved["A"].delete()


@router.delete("/model-b", status_code=status.HTTP_204_NO_CONTENT, summary="Forget B (admin)")
def disconnect_model_b(_: AdminUser, saved: ModelConnectionsDep) -> None:
    saved["B"].delete()


def _connect(model: ModelName, body: ModelAddress, saved: ModelConnectionRepository) -> None:
    """The address and the key are tried first, and saved only if they work."""
    key = body.api_key.get_secret_value().strip()
    problem = _try(model, body.url, key)
    if problem:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, problem)
    saved.save(body.url, key)


def _answers(settings: Settings, model: ModelName) -> bool:
    """Whether this model, and not the other one, runs at its address."""
    url, _ = model_address(settings, model)
    if not url:
        return False
    try:
        answer = httpx.get(f"{url}/health", timeout=5)
        return answer.is_success and answer.json().get("model") == f"model_{model.lower()}"
    except (httpx.HTTPError, httpx.InvalidURL, ValueError, AttributeError):
        return False


def _try(model: ModelName, url: str, key: str) -> str | None:
    """Ask for one word. Returns what is wrong, or None."""
    try:
        answer = httpx.post(
            f"{url}/v1/chat/completions",
            headers={"Authorization": f"Bearer {key}"},
            json={
                "model": f"model_{model.lower()}",
                "max_tokens": 1,
                "messages": [{"role": "user", "content": "Hi"}],
            },
            timeout=90,
        )
    except (httpx.HTTPError, httpx.InvalidURL, UnicodeEncodeError):
        return f"Model {model} does not answer at this address. Check that Colab is still running."
    if answer.status_code == 401:
        return f"Model {model} refused the key. Copy MODEL_{model}_API_KEY from Colab again."
    if not answer.is_success:
        return (
            f"This address answered with status {answer.status_code}. "
            f"Is it Model {model}'s server?"
        )
    return None

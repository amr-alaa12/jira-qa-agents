"""Connections API: which parts of the pipeline work, and where Model B runs.

Model B's address changes every time it starts on Colab. An administrator can
save the new one here, which needs no redeploy. It replaces MODEL_B_URL and
MODEL_B_API_KEY.
"""

from __future__ import annotations

from typing import Annotated
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field, SecretStr, StringConstraints, field_validator

from backend.auth import AdminUser, CurrentUser
from backend.pipeline import ConnectedSettings, ModelBConnectionDep, PartsDep, part_names

router = APIRouter(prefix="/connections", tags=["connections"])
LOCAL_HOSTS = ("localhost", "127.0.0.1")


class PartState(BaseModel):
    name: str
    connected: bool


class Connections(BaseModel):
    model_b_ready: bool = Field(description="Model B's server answers now.")
    model_b_saved: bool = Field(description="Its address was saved here, not in the environment.")
    parts: list[PartState] = Field(description="What a run needs.")


class ModelBAddress(BaseModel):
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
    _: CurrentUser, settings: ConnectedSettings, saved: ModelBConnectionDep, parts: PartsDep
) -> Connections:
    return Connections(
        model_b_ready=bool(settings.model_b_url) and _answers(settings.model_b_url),
        model_b_saved=saved.exists(),
        parts=[
            PartState(name=name, connected=part is not None)
            for name, part in part_names(parts).items()
        ],
    )


@router.put("/model-b", status_code=status.HTTP_204_NO_CONTENT, summary="Connect Model B (admin)")
def connect_model_b(body: ModelBAddress, _: AdminUser, saved: ModelBConnectionDep) -> None:
    """The address and the key are tried first, and saved only if they work."""
    key = body.api_key.get_secret_value().strip()
    problem = _try(body.url, key)
    if problem:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, problem)
    saved.save(body.url, key)


@router.delete("/model-b", status_code=status.HTTP_204_NO_CONTENT, summary="Forget it (admin)")
def disconnect_model_b(_: AdminUser, saved: ModelBConnectionDep) -> None:
    saved.delete()


def _answers(url: str) -> bool:
    try:
        return httpx.get(f"{url}/health", timeout=5).is_success
    except (httpx.HTTPError, httpx.InvalidURL):
        return False


def _try(url: str, key: str) -> str | None:
    """Ask for one word. Returns what is wrong, or None."""
    try:
        answer = httpx.post(
            f"{url}/v1/chat/completions",
            headers={"Authorization": f"Bearer {key}"},
            json={
                "model": "model_b",
                "max_tokens": 1,
                "messages": [{"role": "user", "content": "Hi"}],
            },
            timeout=90,
        )
    except (httpx.HTTPError, httpx.InvalidURL, UnicodeEncodeError):
        return "Model B does not answer at this address. Check that Colab is still running."
    if answer.status_code == 401:
        return "Model B refused the key. Copy MODEL_B_API_KEY from Colab again."
    if not answer.is_success:
        return f"This address answered with status {answer.status_code}. Is it Model B's server?"
    return None

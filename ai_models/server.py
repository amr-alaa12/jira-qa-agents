"""Serves Model B over HTTP, on the computer or Colab that has the GPU.

    uvicorn ai_models.server:app --port 8100

It speaks the OpenAI chat format, so the backend's model gateway can call it.
Every request needs ``Authorization: Bearer <MODEL_B_API_KEY>``.
"""

from __future__ import annotations

import os
import secrets
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Any, Literal

from fastapi import FastAPI, Header, HTTPException, Request
from pydantic import BaseModel, Field

_one_at_a_time = threading.Lock()  # one GPU, one answer at a time


class Message(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str


class ChatRequest(BaseModel):
    model: Literal["model_b"]
    messages: list[Message] = Field(min_length=1)
    max_tokens: int = Field(default=900, ge=1, le=2048)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    if not os.getenv("MODEL_B_API_KEY"):
        raise RuntimeError("Set MODEL_B_API_KEY (the same value as in the backend's .env).")
    if getattr(app.state, "model", None) is None:
        from ai_models.model_b import ModelB  # needs torch, so not imported by the backend

        app.state.model = ModelB(allow_cpu=os.getenv("MODEL_B_ALLOW_CPU") == "1")
    yield


app = FastAPI(title="Model B", lifespan=lifespan)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "model": "model_b"}


@app.post("/v1/chat/completions")
def chat(
    body: ChatRequest, request: Request, authorization: Annotated[str, Header()] = ""
) -> dict[str, Any]:
    expected = f"Bearer {os.environ['MODEL_B_API_KEY']}"
    if not secrets.compare_digest(authorization.encode(), expected.encode()):
        raise HTTPException(401, "Wrong or missing API key.")
    with _one_at_a_time:
        answer = request.app.state.model.chat(
            [message.model_dump() for message in body.messages], body.max_tokens
        )
    return {
        "object": "chat.completion",
        "model": body.model,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": answer.text},
                "finish_reason": "stop" if answer.finished else "length",
            }
        ],
        "usage": {
            "prompt_tokens": answer.tokens_in,
            "completion_tokens": answer.tokens_out,
            "total_tokens": answer.tokens_in + answer.tokens_out,
        },
    }

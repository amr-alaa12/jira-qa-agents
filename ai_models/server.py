"""Serves Model A or Model B over HTTP, on the computer or Colab that has the GPU.

    uvicorn ai_models.server:model_a --port 8110
    uvicorn ai_models.server:model_b --port 8100

It speaks the OpenAI chat format, so the backend's model gateway can call it.
Every request needs ``Authorization: Bearer <MODEL_A_API_KEY or MODEL_B_API_KEY>``.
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


class Message(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str


class ChatRequest(BaseModel):
    model: str
    messages: list[Message] = Field(min_length=1)
    max_tokens: int = Field(default=900, ge=1, le=2048)


def create_app(model_id: Literal["model_a", "model_b"]) -> FastAPI:
    name = f"Model {model_id[-1].upper()}"
    key_name = f"{model_id.upper()}_API_KEY"
    one_at_a_time = threading.Lock()  # one GPU, one answer at a time

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if not os.getenv(key_name):
            raise RuntimeError(f"Set {key_name} (the same value as in the backend's .env).")
        if getattr(app.state, "model", None) is None:
            from ai_models import writers  # needs torch, so not imported by the backend

            writer = getattr(writers, model_id.upper())
            allow_cpu = os.getenv(writer.env("ALLOW_CPU")) == "1"
            app.state.model = writers.TrainedModel(writer, allow_cpu=allow_cpu)
        yield

    app = FastAPI(title=name, lifespan=lifespan)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "model": model_id}

    @app.post("/v1/chat/completions")
    def chat(
        body: ChatRequest, request: Request, authorization: Annotated[str, Header()] = ""
    ) -> dict[str, Any]:
        expected = f"Bearer {os.environ[key_name]}"
        if not secrets.compare_digest(authorization.encode(), expected.encode()):
            raise HTTPException(401, "Wrong or missing API key.")
        if body.model != model_id:
            raise HTTPException(404, f"This server runs {name}, not {body.model}.")
        with one_at_a_time:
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

    return app


model_a = create_app("model_a")
model_b = create_app("model_b")
app = model_b  # copies of Run_Model_B.ipynb that are already in use start this name

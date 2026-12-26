"""Bearer-authenticated inference service. Run on the machine holding Model D."""

import os
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, Header, HTTPException, Request
from pydantic import BaseModel, Field

from ai_models.model_d import ModelD


class TriageRequest(BaseModel):
    text: str = Field(min_length=1, max_length=32768)


@asynccontextmanager
async def lifespan(app: FastAPI):
    key = os.environ.get("MODEL_D_API_KEY", "").strip()
    if len(key) < 32 or not key.isascii() or not key.isprintable():
        raise RuntimeError(
            "Set a random MODEL_D_API_KEY of at least 32 printable ASCII characters."
        )
    app.state.authorization = f"Bearer {key}".encode()
    model = ModelD(Path(os.getenv("MODEL_D_DIR", "ai_models/models/model_d")))
    model.predict("Startup check")
    app.state.model = model
    yield


app = FastAPI(
    title="Model D", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None
)


def authorize(request: Request, authorization: str):
    if not secrets.compare_digest(
        authorization.encode(), request.app.state.authorization
    ):
        raise HTTPException(401, "Wrong or missing API key.")


@app.get("/health")
def health(request: Request, authorization: Annotated[str, Header()] = ""):
    authorize(request, authorization)
    return {"status": "ok", "model": "model_d"}


@app.post("/v1/triage")
def triage(
    body: TriageRequest, request: Request, authorization: Annotated[str, Header()] = ""
):
    authorize(request, authorization)
    label, confidence = request.app.state.model.predict(body.text)
    return {"label": label, "confidence": confidence}

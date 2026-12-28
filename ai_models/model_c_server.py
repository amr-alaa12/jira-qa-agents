"""Bearer-authenticated Model C API. Run in a separate GPU worker."""
from contextlib import asynccontextmanager
import os
import secrets
from typing import Annotated, Literal

from fastapi import FastAPI, Header, HTTPException, Request
from pydantic import BaseModel, Field

from ai_models.model_c import ModelC
from ai_models.prompts import requirement


class ReviewRequest(BaseModel):
    track: Literal["CODE", "TEST"]
    requirement: str = Field(min_length=1, max_length=32768)
    artifact: str = Field(min_length=1, max_length=131072)


@asynccontextmanager
async def lifespan(app: FastAPI):
    key = os.environ.get("MODEL_C_API_KEY", "").strip()
    if len(key) < 32 or not key.isascii() or not key.isprintable():
        raise RuntimeError("Set a random MODEL_C_API_KEY of at least 32 printable ASCII characters.")
    app.state.authorization = f"Bearer {key}".encode()
    model = ModelC(allow_cpu=os.environ.get("MODEL_C_ALLOW_CPU") == "1")
    # Readiness means a real forward pass succeeded, not just that the process started.
    result = model.review("CODE", requirement("Return the value 1.", "def value():"), "def value():\n    return 1")
    if not 0 <= result["score"] <= 1:
        raise RuntimeError("Model C returned an invalid startup score.")
    app.state.model = model
    yield


app = FastAPI(title="Model C", lifespan=lifespan, docs_url=None,
              redoc_url=None, openapi_url=None)


def authorize(request: Request, authorization: str) -> None:
    if not secrets.compare_digest(authorization.encode(), request.app.state.authorization):
        raise HTTPException(401, "Wrong or missing API key.")


@app.get("/health")
def health(request: Request, authorization: Annotated[str, Header()] = ""):
    authorize(request, authorization)
    return {"status": "ok", "model": "model_c"}


@app.post("/v1/review")
def review(body: ReviewRequest, request: Request,
           authorization: Annotated[str, Header()] = ""):
    authorize(request, authorization)
    try:
        return request.app.state.model.review(body.track, body.requirement, body.artifact)
    except Exception:
        raise HTTPException(503, "Model C inference failed.") from None

"""FastAPI application. Run with: ``uvicorn backend.main:app --reload``."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse
from pymongo.errors import PyMongoError

from backend import auth
from backend.api import config, drafts, runs, stories, test_cases
from backend.db import init_db
from backend.settings import ConfigurationError, get_settings


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    try:
        init_db()
    except PyMongoError as exc:
        raise ConfigurationError(
            f"Cannot reach MongoDB at {get_settings().mongodb_uri}. "
            "Start MongoDB (or fix MONGODB_URI in .env)."
        ) from exc
    yield


def create_app() -> FastAPI:
    app = FastAPI(
        title="Jira QA Agents API",
        version="0.1.0",
        description="Backend of the Jira UI Automation System Using Self-Healing.",
        lifespan=lifespan,
    )
    app.include_router(auth.router)
    app.include_router(auth.users_router)
    app.include_router(config.router)
    app.include_router(stories.router)
    app.include_router(drafts.router)
    app.include_router(test_cases.router)
    app.include_router(runs.story_router)
    app.include_router(runs.router)

    @app.exception_handler(ConfigurationError)
    async def configuration_error(_: Request, exc: ConfigurationError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"detail": f"Server is not configured: {exc}"},
        )

    @app.get("/health", tags=["health"])
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()

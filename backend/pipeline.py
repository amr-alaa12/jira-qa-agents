"""Connects the real parts to the Designer.

To connect a part, build it in ``get_parts``. Nothing else has to change. The
protocols that each part must follow are in ``designer.py``.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Annotated

from fastapi import Depends
from pymongo.database import Database

from backend.auth import SettingsDep
from backend.db import get_database
from backend.designer import Designer, Generator, Reviewer, Sandbox, Triage
from backend.model_b_generator import ModelBGenerator
from backend.model_c_reviewer import model_c
from backend.model_gateway import ModelGateway, model_b_provider
from backend.repositories import ModelBConnectionRepository
from backend.sandbox import SandboxRunner
from backend.security import FernetTokenCipher
from backend.settings import Settings
from backend.triage_agent import model_d


@dataclass(frozen=True)
class Parts:
    """``None``: not connected yet."""

    test_generator: Generator | None = None
    code_generator: Generator | None = None
    reviewer: Reviewer | None = None
    sandbox: Sandbox | None = None
    triage: Triage | None = None


class PartsMissingError(RuntimeError):
    """A run cannot start, because a part of the pipeline is not connected."""


def get_model_b_connection(
    settings: SettingsDep, db: Annotated[Database, Depends(get_database)]
) -> ModelBConnectionRepository:
    return ModelBConnectionRepository(db, FernetTokenCipher(settings.token_encryption_key))


ModelBConnectionDep = Annotated[ModelBConnectionRepository, Depends(get_model_b_connection)]


def connected_settings(settings: SettingsDep, saved: ModelBConnectionDep) -> Settings:
    """The settings, with Model B's address from the app if one was saved there."""
    connection = saved.get()
    if connection is None:
        return settings
    url, api_key = connection
    return replace(settings, model_b_url=url, model_b_api_key=api_key)


ConnectedSettings = Annotated[Settings, Depends(connected_settings)]


def model_b_generator(settings: Settings) -> Generator | None:
    if not settings.model_b_url:
        return None
    gateway = ModelGateway()
    gateway.register("B", model_b_provider(settings.model_b_url, settings.model_b_api_key))
    return ModelBGenerator(gateway)


def get_parts(settings: ConnectedSettings) -> Parts:
    generator = model_b_generator(settings)
    return Parts(
        test_generator=generator,
        code_generator=generator,
        reviewer=model_c(settings.model_c_url, settings.model_c_api_key),
        sandbox=SandboxRunner(),
        triage=model_d(settings.model_d_path, settings.model_d_url, settings.model_d_api_key),
    )


PartsDep = Annotated[Parts, Depends(get_parts)]


def part_names(parts: Parts) -> dict[str, object | None]:
    return {
        "Test generator (Model B)": parts.test_generator,
        "Code generator (Model B)": parts.code_generator,
        "Reviewer (Model C)": parts.reviewer,
        "Sandbox": parts.sandbox,
        "Triage (Model D)": parts.triage,
    }


def build_designer(db: Database, parts: Parts) -> Designer:
    missing = [name for name, part in part_names(parts).items() if part is None]
    if missing:
        raise PartsMissingError(f"Runs cannot start yet. Not connected: {', '.join(missing)}.")
    return Designer(
        db,
        test_generator=parts.test_generator,
        code_generator=parts.code_generator,
        reviewer=parts.reviewer,
        sandbox=parts.sandbox,
        triage=parts.triage,
    )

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
from backend.designer import MODELS, Designer, Generator, Reviewer, Sandbox, Triage
from backend.model_c_reviewer import model_c
from backend.model_gateway import ModelGateway, trained_model_provider
from backend.model_generator import ModelGenerator
from backend.repositories import ModelConnectionRepository
from backend.sandbox import SandboxRunner
from backend.schemas import ModelName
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
    writers: tuple[ModelName, ...] = ()  # the models behind the generators


class PartsMissingError(RuntimeError):
    """A run cannot start, because a part of the pipeline is not connected."""


def get_model_connections(
    settings: SettingsDep, db: Annotated[Database, Depends(get_database)]
) -> dict[ModelName, ModelConnectionRepository]:
    cipher = FernetTokenCipher(settings.token_encryption_key)
    return {model: ModelConnectionRepository(db, cipher, model) for model in MODELS}


ModelConnectionsDep = Annotated[
    dict[ModelName, ModelConnectionRepository], Depends(get_model_connections)
]


def connected_settings(settings: SettingsDep, saved: ModelConnectionsDep) -> Settings:
    """The settings, with the addresses of Models A and B that were saved in the app."""
    changes = {}
    for model, connections in saved.items():
        connection = connections.get()
        if connection is not None:
            name = f"model_{model.lower()}"
            changes[f"{name}_url"], changes[f"{name}_api_key"] = connection
    return replace(settings, **changes)


ConnectedSettings = Annotated[Settings, Depends(connected_settings)]


def model_address(settings: Settings, model: ModelName) -> tuple[str, str]:
    """The address and the key; an empty address if the model is not connected."""
    name = f"model_{model.lower()}"
    return getattr(settings, f"{name}_url"), getattr(settings, f"{name}_api_key")


def connected_models(settings: Settings) -> list[ModelName]:
    return [model for model in MODELS if model_address(settings, model)[0]]


def model_generator(settings: Settings) -> ModelGenerator | None:
    """Writes with every connected model. None if there is none."""
    models = connected_models(settings)
    if not models:
        return None
    gateway = ModelGateway()
    for model in models:
        gateway.register(model, trained_model_provider(model, *model_address(settings, model)))
    return ModelGenerator(gateway)


def get_parts(settings: ConnectedSettings) -> Parts:
    generator = model_generator(settings)
    return Parts(
        writers=tuple(connected_models(settings)),
        test_generator=generator,
        code_generator=generator,
        reviewer=model_c(settings.model_c_url, settings.model_c_api_key),
        sandbox=SandboxRunner(),
        triage=model_d(settings.model_d_path, settings.model_d_url, settings.model_d_api_key),
    )


PartsDep = Annotated[Parts, Depends(get_parts)]


def part_names(parts: Parts) -> dict[str, object | None]:
    # A run needs one of the two models. With both, it compares their files.
    writers = f"Model {parts.writers[0]}" if len(parts.writers) == 1 else "Models A and B"
    return {
        f"Test generator ({writers})": parts.test_generator,
        f"Code generator ({writers})": parts.code_generator,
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

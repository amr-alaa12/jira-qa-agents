"""Connects the real parts to the Designer.

To connect a part, build it in ``get_parts``. Nothing else has to change. The
protocols that each part must follow are in ``designer.py``.
"""

from __future__ import annotations

from dataclasses import dataclass

from pymongo.database import Database

from backend.auth import SettingsDep
from backend.designer import Designer, Generator, Reviewer, Sandbox, Triage
from backend.model_b_generator import ModelBGenerator
from backend.model_gateway import ModelGateway, model_b_provider
from backend.settings import Settings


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


def model_b_generator(settings: Settings) -> Generator | None:
    if not settings.model_b_url:
        return None
    gateway = ModelGateway()
    gateway.register("B", model_b_provider(settings.model_b_url))
    return ModelBGenerator(gateway)


def get_parts(settings: SettingsDep) -> Parts:
    generator = model_b_generator(settings)
    return Parts(
        test_generator=generator,
        code_generator=generator,
        # reviewer=...  Model C
        # sandbox=...   the Sandbox Runner
        # triage=...    Model D
    )


def build_designer(db: Database, parts: Parts) -> Designer:
    names = {
        "a test generator (is MODEL_B_URL set?)": parts.test_generator,
        "a code generator (is MODEL_B_URL set?)": parts.code_generator,
        "the Reviewer": parts.reviewer,
        "the Sandbox": parts.sandbox,
        "Triage": parts.triage,
    }
    missing = [name for name, part in names.items() if part is None]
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

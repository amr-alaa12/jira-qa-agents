"""Config API: read by any signed-in user, changed by admins only."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from pymongo.database import Database

from backend.auth import AdminUser, CurrentUser
from backend.db import get_database
from backend.repositories import ConfigRepository
from backend.schemas import Config, HealRules

router = APIRouter(prefix="/config", tags=["config"])


class ConfigUpdate(BaseModel):
    """Request body for PUT /config; out-of-range values are rejected (422).

    A setting that is left out keeps its saved value, so its default here is
    never used.
    """

    threshold: float = Field(None, ge=0, le=1, description="Minimum score, 0 to 1.")
    pass_runs: int = Field(None, ge=1, description="Test runs that must all pass.")
    max_reruns: int = Field(None, ge=1, description="Re-runs allowed for environment errors.")
    max_heals_default: int = Field(None, ge=1, description="Heal limit without story points.")
    heal_rules: HealRules = Field(None, description="Heal limit from the size and priority.")
    models: dict[str, str] = Field(
        None,
        description="Optional role-to-model assignment (model_a, model_b, reviewer, triage).",
    )


def get_config_repository(
    db: Annotated[Database, Depends(get_database)],
) -> ConfigRepository:
    return ConfigRepository(db)


ConfigRepoDep = Annotated[ConfigRepository, Depends(get_config_repository)]


@router.get("", response_model=Config, summary="Current pipeline settings")
def read_config(_: CurrentUser, repo: ConfigRepoDep) -> Config:
    return repo.get()


@router.put("", response_model=Config, summary="Change pipeline settings (admin)")
def update_config(body: ConfigUpdate, _: AdminUser, repo: ConfigRepoDep) -> Config:
    changes = {name: getattr(body, name) for name in body.model_fields_set}
    return repo.update(repo.get().model_copy(update=changes))

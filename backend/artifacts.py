"""Artifact storage: the tests, code, logs and reports of each story.

Every file is saved in the database, so a link to it works on any server, and
also under ``storage/artifacts/<story_key>/`` (not in git) if the disk is
writable.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import get_args

from backend.db import get_database
from backend.domain import Artifact, ArtifactKind
from backend.repositories import ArtifactRepository
from backend.settings import ROOT_DIR

ARTIFACTS_DIR = ROOT_DIR / "storage" / "artifacts"

logger = logging.getLogger(__name__)

MAX_BYTES = 5_000_000  # one MongoDB document holds at most 16 MB
_CUT = "\n[cut: this file was too long to save]\n"

_DEFAULT_EXTENSIONS: dict[str, str] = {
    "tests": "py",
    "code": "py",
    "log": "log",
    "report": "json",
}
# Story keys and extensions become part of a path, so "../x" must be refused.
_SAFE_KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")
_SAFE_EXTENSION = re.compile(r"[a-z0-9]+")


def save_artifact(
    story_key: str,
    kind: ArtifactKind,
    content: str,
    *,
    extension: str | None = None,
    site_id: str | None = None,
    repository: ArtifactRepository | None = None,
) -> Artifact:
    """Save ``content`` as a new file and record it. Never overwrites."""
    if kind not in get_args(ArtifactKind):
        raise ValueError(f"Unknown artifact kind: {kind!r}")
    extension = extension or _DEFAULT_EXTENSIONS[kind]
    if not _SAFE_KEY.fullmatch(story_key) or not _SAFE_EXTENSION.fullmatch(extension):
        raise ValueError(f"Unsafe artifact name: {story_key!r} / {extension!r}")
    repository = repository or _repository()

    path = _save_on_disk(story_key, kind, extension, content)
    try:
        return repository.add(
            Artifact(
                site_id=site_id,
                story_key=story_key,
                kind=kind,
                file_path=_stored_path(path) if path else "",
                file_name=path.name if path else f"{kind}.{extension}",
                content=_limited(content),
            )
        )
    except Exception:
        if path:
            path.unlink(missing_ok=True)  # no file without a record
        raise


def _save_on_disk(story_key: str, kind: str, extension: str, content: str) -> Path | None:
    """``None`` if the disk cannot be written, as on Vercel."""
    folder = ARTIFACTS_DIR / story_key
    try:
        folder.mkdir(parents=True, exist_ok=True)
        return _write_new_file(folder, kind, extension, content)
    except OSError as exc:
        logger.warning("Artifact kept in the database only: %s", exc)
        return None


def _limited(content: str) -> str:
    data = content.encode("utf-8", errors="replace")
    if len(data) <= MAX_BYTES:
        return data.decode("utf-8")
    return data[:MAX_BYTES].decode("utf-8", errors="ignore") + _CUT


def list_artifacts(
    story_key: str, *, repository: ArtifactRepository | None = None
) -> list[Artifact]:
    """All artifacts of a story, oldest first."""
    return (repository or _repository()).list(story_key)


def _repository() -> ArtifactRepository:
    return ArtifactRepository(get_database())


def _write_new_file(folder: Path, kind: str, extension: str, content: str) -> Path:
    number = 1
    while True:
        path = folder / f"{kind}_{number}.{extension}"
        try:
            # "x" fails if the file exists, so two runs can't share a name.
            with path.open("x", encoding="utf-8", newline="\n") as file:
                file.write(content)
            return path
        except FileExistsError:
            number += 1


def _stored_path(path: Path) -> str:
    """Relative to the project, so records still work on another machine."""
    if path.is_relative_to(ROOT_DIR):
        path = path.relative_to(ROOT_DIR)
    return path.as_posix()

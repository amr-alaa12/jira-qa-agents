"""Checks vercel.json: a mistake there appears only after a deployment."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

from backend.main import app

ROOT = Path(__file__).resolve().parent.parent
CONFIG = json.loads((ROOT / "vercel.json").read_text(encoding="utf-8"))
LIST_FILES = """
import sys, backend.main
from prototype.model import predict
print(predict.MODEL_PATH)
for module in list(sys.modules.values()):
    print(getattr(module, "__file__", None))
"""


def _pattern(glob: str) -> str:
    pattern = re.escape(glob).replace(r"\*\*/", "(.*/)?").replace(r"\*\*", ".*")
    return pattern.replace(r"\*", "[^/]*")


def test_every_file_the_backend_needs_is_deployed():
    printed = subprocess.run(
        [sys.executable, "-c", LIST_FILES], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.splitlines()
    needed = {
        Path(line).relative_to(ROOT).as_posix()
        for line in printed
        if line.startswith(str(ROOT)) and "site-packages" not in line
    }
    assert "backend/main.py" in needed
    excluded = CONFIG["services"]["backend"]["functions"]["backend/main.py"]["excludeFiles"]
    globs = excluded.strip("{}").split(",")
    lost = [name for name in needed if any(re.fullmatch(_pattern(glob), name) for glob in globs)]
    assert lost == []


def test_new_api_paths_reach_the_backend():
    def service(path: str) -> str:
        for rule in CONFIG["rewrites"]:
            if re.fullmatch(rule["source"].replace(".svg", r"\.svg"), path):
                return rule["destination"]["service"]
        raise AssertionError(path)

    assert {service(path) for path in ("/", "/assets/index.js", "/favicon.svg")} == {"frontend"}
    paths = [*app.openapi()["paths"], "/docs", "/openapi.json", "/any-new-feature"]
    assert {service(path) for path in paths} == {"backend"}

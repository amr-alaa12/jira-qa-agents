"""Container entrypoint. No generated source is evaluated in the backend."""

import base64
import json
import subprocess
import sys
import tempfile
from pathlib import Path


def main():
    timeout = int(sys.argv[1])
    code, tests = json.loads(base64.b64decode("".join(sys.argv[2:])))
    work = Path(tempfile.mkdtemp())
    (work / "solution.py").write_text(code, encoding="utf-8")
    (work / "test_solution.py").write_text(tests, encoding="utf-8")
    try:
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "-q",
                "-p",
                "no:cacheprovider",
                "--tb=short",
                "--color=no",
                "test_solution.py",
            ],
            check=False,
            cwd=work,
            timeout=timeout,
            stdin=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired:
        print("Sandbox deadline exceeded", flush=True)
        return 124
    return result.returncode if result.returncode >= 0 else 128 - result.returncode


if __name__ == "__main__":
    sys.exit(main())

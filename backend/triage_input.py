"""Turns one failed run into the exact text Model D reads.
Adapted from the training formatter. focus_log selects a specific failure in a batch."""

import ast
import re

LABELS = ["CODE_BUG", "TEST_CASE_ISSUE", "FLAKY", "ENVIRONMENT"]
LIMITS = {"requirement": 900, "log": 1300, "tests": 1300, "code": 1700}


def clean_python(src):
    """Same formatting for every file: no comments, no docstrings."""
    try:
        tree = ast.parse(src)
    except (SyntaxError, ValueError):
        return src.strip()
    for n in ast.walk(tree):
        if isinstance(
            n, (ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef, ast.Module)
        ):
            b = n.body
            if (
                b
                and isinstance(b[0], ast.Expr)
                and isinstance(b[0].value, ast.Constant)
                and isinstance(b[0].value.value, str)
            ):
                n.body = b[1:] or ([] if isinstance(n, ast.Module) else [ast.Pass()])
    return ast.unparse(tree)


def cut(text, limit):
    text = text.strip()
    if len(text) <= limit:
        return text
    head = int(limit * 0.65)
    return text[:head] + "\n...\n" + text[-(limit - head) :]


def failing_tests(log):
    return list(
        dict.fromkeys(
            re.findall(r"^(?:FAILED|ERROR) [^\s:]+::(?:\w+::)?(\w+)", log, re.MULTILINE)
        )
    )


def keep_failing(tests, names):
    """Imports, helpers and only the tests that failed (max 3)."""
    try:
        tree = ast.parse(tests)
    except (SyntaxError, ValueError):
        return tests
    names = set(names[:3])

    def drop(n):
        return (
            isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
            and n.name.startswith("test")
            and n.name not in names
        )

    if not names:
        return tests
    for n in tree.body:
        if isinstance(n, ast.ClassDef):
            n.body = [m for m in n.body if not drop(m)] or [ast.Pass()]
    tree.body = [n for n in tree.body if not drop(n)]
    return ast.unparse(tree)


def clean_log(log):
    log = re.sub(r"/tmp/[\w./-]*?/(?=[\w.-]+)", "", log)
    log = re.sub(r"\bin \d+\.\d+s\b", "", log)
    log = re.sub(r"0x[0-9a-f]{6,}", "0x0", log)
    m = re.search(r"=+ (FAILURES|ERRORS) =+", log)
    if m:
        log = log[m.end() :]
    log = re.sub(r"^[\s^~]+$", "", log, flags=re.MULTILINE)
    log = re.sub(r"[=_-]{6,}( short test summary info)?", "", log)
    log = re.sub(r"^\d+ (failed|passed|error).*$", "", log, flags=re.MULTILINE)
    log = re.sub(r"^(FAILED|ERROR) .*$", "", log, flags=re.MULTILINE)
    return re.sub(r"\n\s*\n+", "\n", log).strip()


def build(requirement, code, tests, runs, *, focus_log=None):
    """runs: list of (passed: bool, pytest output: str), one per sandbox run."""
    failed = [log for ok, log in runs if not ok]
    if focus_log:
        failed = [focus_log]
    lines, names = [], []
    for i, (ok, log) in enumerate(runs, 1):
        f = failing_tests(log)
        names += f
        lines.append(f"run {i}: " + ("PASSED" if ok else "FAILED " + ", ".join(f[:3])))
    names = list(dict.fromkeys(names))
    tests = keep_failing(clean_python(tests), names) if tests else "n/a"
    code = clean_python(code) if code else "n/a"
    return (
        "RESULTS\n"
        + "\n".join(lines)
        + f"\n\nREQUIREMENT\n{cut(requirement, LIMITS['requirement'])}"
        f"\n\nLOG\n{cut(clean_log(failed[0]) if failed else 'n/a', LIMITS['log'])}"
        f"\n\nTESTS\n{cut(tests, LIMITS['tests'])}"
        f"\n\nCODE\n{cut(code, LIMITS['code'])}"
    )

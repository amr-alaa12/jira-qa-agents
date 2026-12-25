"""Evidence report: what the human expert reads before approving a story."""

from __future__ import annotations

import re

from backend.artifacts import save_artifact
from backend.domain import Artifact
from backend.repositories import ArtifactRepository
from backend.schemas import EvidenceReport, RunResult, StoryRun


def build_evidence_report(run: StoryRun) -> EvidenceReport:
    """Collect the evidence of a run whose tests all passed."""
    if run.tests is None or run.code is None:
        raise ValueError(f"{run.story_key} has no selected tests and code to report.")
    return EvidenceReport(
        story_key=run.story_key,
        tests=run.tests.content,
        code=run.code.content,
        scores=run.scores,
        run_results=run.run_results,
        triage_results=run.triage_results,
        heals_used=run.heals_used,
    )


def save_evidence_report(
    report: EvidenceReport,
    *,
    site_id: str | None = None,
    repository: ArtifactRepository | None = None,
) -> tuple[Artifact, Artifact]:
    """Save the report as JSON (for the app) and Markdown (for people)."""
    as_json = save_artifact(
        report.story_key, "report", report.model_dump_json(indent=2),
        extension="json", site_id=site_id, repository=repository,
    )
    as_markdown = save_artifact(
        report.story_key, "report", to_markdown(report),
        extension="md", site_id=site_id, repository=repository,
    )
    return as_json, as_markdown


def to_markdown(report: EvidenceReport) -> str:
    lines = [
        f"# Evidence report: {report.story_key}",
        "",
        f"- Heals used: {report.heals_used}",
        f"- Sandbox runs: {len(report.run_results)}",
        "",
        "## Scores",
        "",
        *_table(
            ("Track", "Model", "Score", "Feedback"),
            [(s.track, s.model, f"{s.score:.2f}", s.feedback) for s in report.scores],
        ),
        "",
        "## Sandbox runs",
        "",
        *_table(
            ("Run", "Result", "Failed tests", "Log"),
            [
                (
                    run.run_number,
                    run_outcome(run),
                    ", ".join(f.test_name for f in run.failures),
                    run.log_path or "",
                )
                for run in report.run_results
            ],
        ),
        "",
        "## Triage",
        "",
        *_table(
            ("Test", "Category", "Track", "Reason"),
            [
                (t.failure.test_name, t.category, t.culprit_track or "", t.reason)
                for t in report.triage_results
            ],
        ),
        "",
        "## Tests",
        "",
        *_code_block(report.tests),
        "",
        "## Code",
        "",
        *_code_block(report.code),
        "",
    ]
    return "\n".join(lines)


def run_outcome(run: RunResult) -> str:
    if run.environment_error:
        return "environment error"
    return "passed" if run.passed else "failed"


def _table(header: tuple[str, ...], rows: list[tuple[object, ...]]) -> list[str]:
    if not rows:
        return ["None."]

    def line(cells: tuple[object, ...]) -> str:
        # A line break or a pipe inside a cell would break the table.
        clean = (" ".join(str(cell).split()).replace("|", "\\|") for cell in cells)
        return f"| {' | '.join(clean)} |"

    return [line(header), line(("---",) * len(header)), *map(line, rows)]


def _code_block(content: str) -> list[str]:
    # The fence must be longer than any run of backticks inside the content.
    longest = max((len(ticks) for ticks in re.findall(r"`+", content)), default=0)
    fence = "`" * max(3, longest + 1)
    return [f"{fence}python", content.rstrip("\n"), fence]
